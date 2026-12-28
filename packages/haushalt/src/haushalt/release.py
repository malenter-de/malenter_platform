"""Release checked budget plans into ``published.*`` and write the dataset files.

Command-line interface::

    python -m haushalt.release --instance <dir> --out <dir> --released-by <name> [--note <text>]

The database connection URL is read from :mod:`malenter.config`
(``MALENTER_DATABASE_URL``). The database release runs in a single transaction
using only the privileges of ``malenter_release``.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import psycopg

from haushalt.account_figures import AccountFiguresSummary, attach_account_figures
from haushalt.answers import (
    ACCOUNTS_UNIT_SLUG,
    AmountRow,
    CaveatCheckRow,
    CorrectionRow,
    DocumentRow,
    DroppedItemRow,
    FlowCheckRow,
    HeldBackRow,
    IncomeCheckRow,
    InvestmentCheckRow,
    LensUnitCheckRow,
    PublishedRelease,
    ResultCheckRow,
    SupplementCheckRow,
    SupplementOverallRow,
    TaxOverviewCorrectionRow,
    TaxOverviewRow,
    UnitRow,
    compute_lens_unit_checks,
)
from haushalt.caveats import compute_caveat_checks
from haushalt.export import (
    PUBLISHED_TABLES,
    TableSpec,
    build_datapackage,
    load_table_spec,
    resolve_spec_tables_dir,
    write_amounts_parquet,
    write_datapackage,
)
from haushalt.income import compute_income_checks
from haushalt.instance import (
    Amend,
    Assign,
    Correction,
    CorrectionsError,
    HoldBack,
    InstanceConfig,
    InstanceConfigError,
    QuestionSlotConfig,
    Refile,
    SupplementUnit,
    TaxOverviewCell,
    TaxOverviewColumn,
    TopicConfig,
    TopicsConfigError,
    ZeroTable,
    load_corrections,
    load_instance,
    load_topics_config,
    validate_corrections,
)
from haushalt.load import ACCOUNT_FIGURE_READERS, ACCOUNTS_UNIT, OVERALL_PLAN_UNIT
from haushalt.schedules import (
    SCHEDULE_CHECK_REFREEZE_HINT,
    SCHEDULE_CHECKS_CSV_COLUMNS,
    SCHEDULE_TABLES_CSV_COLUMNS,
    SCHEDULES_CSV_COLUMNS,
    LoadedScheduleAmount,
    LoadedScheduleCheck,
    LoadedScheduleRow,
    LoadedScheduleTable,
    ReconciledSchedules,
    reconcile_schedules,
    schedule_amount_csv_row,
    schedule_check_csv_row,
    schedule_table_csv_row,
)
from haushalt.series import (
    _load_release_context,
    compute_flow_checks,
    compute_investment_checks,
    compute_result_checks,
)
from haushalt.statement_checks import (
    AccountsColumnCheckRow,
    CashCheckRow,
    compute_accounts_column_checks,
    compute_cash_checks,
)
from haushalt.structure import (
    ColumnKey,
    PlanTree,
    PlanUnit,
    ResultTotals,
    TableAmount,
    TableLine,
    TableRef,
    UnitMismatch,
    UnitRef,
    apply_amends_to_table,
    build_plan_tree,
    check_structure,
    derive_framework_code,
    match_amends,
    match_assigns,
    match_hold_backs,
    match_refiles,
    match_unit_buildings,
    match_unit_moves,
    match_zero_tables,
    plan_totals,
    prove_and_zero_table,
    resolve_refiled_check_status,
)
from haushalt.supplement import (
    AppliedSupplement,
    AppliedSupplementUnit,
    DroppedItemCell,
    HeldBackSupplement,
    LoadedSupplement,
    PlanCell,
    PlanLineState,
    PlanTableState,
    SupplementCell,
    SupplementLine,
    SupplementOverallCell,
    SupplementTable,
    apply_supplements,
)
from haushalt.supplements_api import compute_supplement_checks
from haushalt.tax_overview import (
    AccountsSingleAccount,
    LoadedTaxOverviewAmount,
    LoadedTaxOverviewTable,
    ReleasedTaxOverviewRow,
    TaxOverviewAccountsDiff,
    TaxOverviewCorrectionRecord,
    TaxOverviewUncomparedLine,
    reconcile_tax_overviews,
    serialize_calculated_sources,
)
from haushalt.topics import TopicsValidationError, validate_topics_against_release
from haushaltsrecht import InvalidFrameworkCodeError, StateProfile
from malenter import config, db
from malenter.export import file_digest_and_size, write_csv
from malenter.release import (
    CC_BY_4_0_URL as CC_BY_4_0_URL,
)
from malenter.release import (
    DEFAULT_PROJECT_NAME,
    ReleaseError,
    build_manifest_files,
    commit_staged_dir,
    ensure_utc,
    fetch_area_name,
    fetch_dataset_licence,
    insert_release_rows,
    insert_release_sources_for_documents,
    license_title_and_url,
    next_release_label,
    require_idle_connection,
    stage_release_dir,
    validate_released_by,
    write_manifest,
)
from malenter.release import (
    render_license_text as _render_shared_license_text,
)

DATASET_ID = "haushalt"
ALLOWED_CHECK_STATUSES = frozenset({"exact", "rounding", "sums_only", "unchecked"})
MIN_OVERALL_PLAN_PARSER_VERSION: tuple[int, ...] = (0, 2, 0)


def _is_stale_parser_version(version: str | None) -> bool:
    """Return True when a recorded parser version is below ``MIN_OVERALL_PLAN_PARSER_VERSION``."""
    if not version:
        return False
    parts: list[int] = []
    for chunk in version.strip().split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    if not parts:
        return False
    while len(parts) < len(MIN_OVERALL_PLAN_PARSER_VERSION):
        parts.append(0)
    return tuple(parts[: len(MIN_OVERALL_PLAN_PARSER_VERSION)]) < MIN_OVERALL_PLAN_PARSER_VERSION


AMOUNTS_COLUMNS: tuple[str, ...] = (
    "ars",
    "plan_year",
    "statement",
    "unit_slug",
    "part",
    "position",
    "row_no",
    "item_no",
    "breakdown",
    "is_total",
    "account_groups",
    "label",
    "column_no",
    "kind",
    "fiscal_year",
    "amount_eur",
    "check_status",
    "document_sha256",
    "page",
    "supplement",
    "replaced_amount_eur",
    "replaced_document_sha256",
    "replaced_page",
    "supplement_derived",
    "item_kind",
    "account",
    "product",
    "source_line",
    "replaced_source_line",
)

UNITS_COLUMNS: tuple[str, ...] = (
    "plan_year",
    "slug",
    "level",
    "key",
    "code",
    "name",
    "parent_slug",
    "is_whole_budget",
    "moved_to_year",
    "moved_to_key",
    "building_for_slug",
)

DOCUMENTS_COLUMNS: tuple[str, ...] = (
    "plan_year",
    "kind",
    "title",
    "official_url",
    "sha256",
    "pages",
    "fetched_at",
    "tables",
    "held_back",
    "supplement",
    "source_date",
    "tax_overview_unreadable",
    "skipped_pages",
    "outlined_pages",
    "source_lines",
    "schedules_unreadable",
)

TAX_OVERVIEW_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "line_code",
    "section",
    "is_total",
    "label",
    "fiscal_year",
    "kind",
    "amount_eur",
    "precision_eur",
    "source_kind",
    "source_plan_year",
    "source_supplement",
    "document_sha256",
    "page",
    "selected",
    "footnote",
    "calculated_sources",
)


def _is_plan_year_column(column: ColumnKey, plan_year: int) -> bool:
    return column.kind == "plan" and column.fiscal_year == plan_year


def _split_structure_mismatches(
    mismatches: Sequence[UnitMismatch],
    plan_year: int,
) -> tuple[tuple[UnitMismatch, ...], tuple[UnitMismatch, ...]]:
    """Split unit mismatches into blocking plan-year mismatches and other-year differences."""
    blocking: list[UnitMismatch] = []
    other_year: list[UnitMismatch] = []
    for unit_err in mismatches:
        plan_cols = tuple(
            col_err
            for col_err in unit_err.mismatches
            if _is_plan_year_column(col_err.column, plan_year)
        )
        other_cols = tuple(
            col_err
            for col_err in unit_err.mismatches
            if not _is_plan_year_column(col_err.column, plan_year)
        )
        if plan_cols:
            blocking.append(UnitMismatch(unit=unit_err.unit, mismatches=plan_cols))
        if other_cols:
            other_year.append(UnitMismatch(unit=unit_err.unit, mismatches=other_cols))
    return tuple(blocking), tuple(other_year)


def blocks_release(
    mismatches: tuple[UnitMismatch, ...], plan_year: int
) -> tuple[UnitMismatch, ...]:
    """Return the mismatches that keep a plan out of a release.

    Only the column of the plan's own year decides. In the columns of other
    years a parent may differ from its leaves without a fault: the
    municipality moves units between departments, and a plan prints its
    earlier years under the structure of its own year for the units but not
    always for their totals. Those differences are reported, not judged.
    """
    return tuple(
        mismatch
        for mismatch in mismatches
        if any(_is_plan_year_column(column.column, plan_year) for column in mismatch.mismatches)
    )


@dataclass(frozen=True)
class HeldBackTable:
    """One loaded table omitted from a release together with its reason."""

    unit_slug: str
    level: str
    key: str | None
    statement: str
    part: int
    reason: str
    plan_year: int | None = None
    unit_name: str = ""
    note_en: str | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this held-back table entry for ``manifest.json``."""
        entry: dict[str, Any] = {}
        if self.plan_year is not None:
            entry["plan_year"] = self.plan_year
        entry["unit"] = {
            "slug": self.unit_slug,
            "level": self.level,
            "key": self.key,
            "name": self.unit_name,
        }
        entry["statement"] = self.statement
        entry["part"] = self.part
        entry["reason"] = self.reason
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        return entry


@dataclass(frozen=True)
class RefiledTable:
    """One loaded table filed under another unit during a release, with its reason and note."""

    plan_year: int
    page: int | None
    statement: str
    from_unit_slug: str
    from_level: str
    from_key: str | None
    from_unit_name: str
    to_unit_slug: str
    to_level: str
    to_key: str | None
    to_unit_name: str
    reason: str
    note: str
    part: int = 1
    note_en: str | None = None
    from_code: str | None = None
    group_id: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None
    source_line: int | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied refile entry for ``manifest.json``."""
        entry: dict[str, Any] = {
            "plan_year": self.plan_year,
            "page": self.page,
            "statement": self.statement,
            "from_unit": {
                "slug": self.from_unit_slug,
                "level": self.from_level,
                "key": self.from_key,
                "name": self.from_unit_name,
            },
            "to_unit": {
                "slug": self.to_unit_slug,
                "level": self.to_level,
                "key": self.to_key,
                "name": self.to_unit_name,
            },
            "reason": self.reason,
            "note": self.note,
        }
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        return entry


@dataclass(frozen=True)
class AmendedCell:
    """One loaded amount cell corrected during a release, with its explanation."""

    plan_year: int
    document_sha256: str
    page: int | None
    unit_slug: str
    unit_level: str
    unit_key: str | None
    unit_name: str
    statement: str
    part: int
    row: int
    item: str | None
    label: str
    column: int
    column_kind: str
    fiscal_year: int | None
    printed: int | None
    corrected: int
    note: str
    note_en: str | None = None
    group_id: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None
    source_line: int | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied amend entry for ``manifest.json``."""
        entry: dict[str, Any] = {
            "plan_year": self.plan_year,
            "document": self.document_sha256,
            "page": self.page,
            "unit": {
                "slug": self.unit_slug,
                "level": self.unit_level,
                "key": self.unit_key,
                "name": self.unit_name,
            },
            "statement": self.statement,
            "row": self.row,
            "item": self.item,
            "column": self.column,
            "fiscal_year": self.fiscal_year,
            "printed": self.printed,
            "corrected": self.corrected,
            "note": self.note,
        }
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        if self.source_line is not None:
            entry["source_line"] = self.source_line
        return entry


@dataclass(frozen=True)
class ZeroedTable:
    """One proven ``[[zero_table]]`` correction applied during a release."""

    plan_year: int
    document_sha256: str
    unit_slug: str
    unit_level: str
    unit_key: str | None
    unit_name: str
    statement: str
    part: int
    pages: tuple[int, ...]
    printed_source: str
    evidence_pages: tuple[int, ...]
    reason: str
    note: str
    note_en: str | None = None
    group_id: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None
    printed_totals: tuple[dict[str, Any], ...] = ()

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied zero-table entry for ``manifest.json``."""
        entry: dict[str, Any] = {
            "plan_year": self.plan_year,
            "document": self.document_sha256,
            "unit": {
                "slug": self.unit_slug,
                "level": self.unit_level,
                "key": self.unit_key,
                "name": self.unit_name,
            },
            "statement": self.statement,
            "part": self.part,
            "pages": list(self.pages),
            "printed_source": self.printed_source,
            "evidence_pages": list(self.evidence_pages),
            "reason": self.reason,
            "note": self.note,
        }
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        return entry


@dataclass(frozen=True)
class AssignedCode:
    """One unit given a reviewed product-framework code during a release."""

    plan_year: int
    unit_slug: str
    unit_level: str
    unit_key: str | None
    unit_name: str
    code: str
    reason: str
    note_en: str | None = None

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this applied framework-code assignment for ``manifest.json``."""
        entry: dict[str, Any] = {
            "plan_year": self.plan_year,
            "unit": {
                "slug": self.unit_slug,
                "level": self.unit_level,
                "key": self.unit_key,
                "name": self.unit_name,
            },
            "code": self.code,
            "reason": self.reason,
        }
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        return entry


@dataclass(frozen=True)
class PreviousYearCheck:
    """Exact-cent comparison of an annual accounts' previous-year column against prior accounts."""

    fiscal_year: int
    prior_year: int
    prior_sha256: str
    income_diff_cents: int
    expenses_diff_cents: int
    result_diff_cents: int

    @property
    def matches(self) -> bool:
        """Whether every difference is zero to the cent."""
        return (
            self.income_diff_cents == 0
            and self.expenses_diff_cents == 0
            and self.result_diff_cents == 0
        )


@dataclass(frozen=True)
class PlanComparisonCheck:
    """Whole-euro comparison of a plan's previous-year result column against annual accounts."""

    fiscal_year: int
    plan_year: int
    plan_sha256: str
    income_diff_eur: int
    expenses_diff_eur: int
    result_diff_eur: int


@dataclass(frozen=True)
class AccountsReleaseChecks:
    """Cross-document checks computed during a release for all released annual accounts."""

    previous_year: tuple[PreviousYearCheck, ...] = ()
    plan_comparisons: tuple[PlanComparisonCheck, ...] = ()


@dataclass(frozen=True)
class PlanReleaseSummary:
    """Outcome of checking and (if valid) releasing one loaded budget plan or annual accounts."""

    plan_year: int
    load_id: int
    document_sha256: str
    released: bool
    units: int
    tables_released: int
    held_back_tables: tuple[HeldBackTable, ...]
    structure_mismatches: tuple[UnitMismatch, ...]
    totals: Mapping[ColumnKey, ResultTotals]
    plan_year_totals: ResultTotals | None
    rejection_reason: str | None = None
    kind: str = "budget_plan"
    refiled_tables: tuple[RefiledTable, ...] = ()
    amended_cells: tuple[AmendedCell, ...] = ()
    zeroed_tables: tuple[ZeroedTable, ...] = ()
    assigned_codes: tuple[AssignedCode, ...] = ()
    applied_supplements: tuple[AppliedSupplement, ...] = ()
    held_back_supplements: tuple[HeldBackSupplement, ...] = ()
    warnings: tuple[str, ...] = ()
    skipped_pages: tuple[dict[str, Any], ...] = ()
    outlined_pages: tuple[int, ...] = ()
    tax_overview_unreadable: tuple[dict[str, Any], ...] = ()
    schedules_unreadable: tuple[dict[str, Any], ...] = ()
    diagnostics_recorded: bool = True


@dataclass(frozen=True)
class ReleaseResult:
    """Summary of a :func:`release` run."""

    released: bool
    release_id: int | None
    label: str | None
    released_at: datetime | None
    released_by: str
    licence: str | None
    note: str | None
    out_dir: Path | None
    plans: tuple[PlanReleaseSummary, ...]
    accounts_checks: AccountsReleaseChecks = AccountsReleaseChecks()
    income_checks: tuple[IncomeCheckRow, ...] = ()
    flow_checks: tuple[FlowCheckRow, ...] = ()
    investment_checks: tuple[InvestmentCheckRow, ...] = ()
    result_checks: tuple[ResultCheckRow, ...] = ()
    supplement_checks: tuple[SupplementCheckRow, ...] = ()
    caveat_checks: tuple[CaveatCheckRow, ...] = ()
    lens_unit_checks: tuple[LensUnitCheckRow, ...] = ()
    cash_checks: tuple[CashCheckRow, ...] = ()
    accounts_column_checks: tuple[AccountsColumnCheckRow, ...] = ()
    topics_count: int = 0
    topics_validated: bool = True
    tax_overview_rows: int = 0
    tax_overview_corrections: tuple[TaxOverviewCorrectionRecord, ...] = ()
    tax_overview_accounts_diffs: tuple[TaxOverviewAccountsDiff, ...] = ()
    tax_overview_skipped: tuple[tuple[int, int | None, int, str], ...] = ()
    tax_overview_unapplied: tuple[str, ...] = ()
    tax_overview_uncompared: tuple[TaxOverviewUncomparedLine, ...] = ()
    tax_overview_classified_unlabeled: tuple[tuple[int, int | None, int, int, str], ...] = ()
    schedule_tables: int = 0
    schedule_checks: int = 0
    account_figures: tuple[AccountFiguresSummary, ...] = ()


def compute_accounts_checks(
    accounts_by_year: Mapping[
        int,
        tuple[str, Mapping[ColumnKey, ResultTotals], Mapping[ColumnKey, ResultTotals]],
    ],
    plans: Sequence[PlanReleaseSummary],
) -> AccountsReleaseChecks:
    """Compute non-blocking cross-document checks for released annual accounts.

    Args:
        accounts_by_year: Mapping from closing fiscal year to
            ``(document_sha256, eur_totals_by_column, cents_totals_by_column)``
            for every released annual accounts document with a passing result table.
        plans: Released budget plan summaries (non-accounts).

    Returns:
        :class:`AccountsReleaseChecks` containing exact-cent previous-year checks
        against earlier accounts and whole-euro comparisons against every released
        plan that prints a previous-year result column for a closed year.
    """
    prev_checks: list[PreviousYearCheck] = []
    plan_checks: list[PlanComparisonCheck] = []
    released_plans = sorted(
        (plan for plan in plans if plan.released and plan.kind != "annual_accounts"),
        key=lambda plan: plan.plan_year,
        reverse=True,
    )

    for fiscal_year in sorted(accounts_by_year):
        _sha, eur_totals, cents_totals = accounts_by_year[fiscal_year]

        # 1. Previous-year chain against earlier released annual accounts (in cents).
        prior_entry = accounts_by_year.get(fiscal_year - 1)
        if prior_entry is not None:
            prior_sha, _prior_eur, prior_cents = prior_entry
            cur_prev = cents_totals.get(ColumnKey(kind="result", fiscal_year=fiscal_year - 1))
            prior_actual = prior_cents.get(ColumnKey(kind="result", fiscal_year=fiscal_year - 1))
            if cur_prev is not None and prior_actual is not None:
                prev_checks.append(
                    PreviousYearCheck(
                        fiscal_year=fiscal_year,
                        prior_year=fiscal_year - 1,
                        prior_sha256=prior_sha,
                        income_diff_cents=cur_prev.income - prior_actual.income,
                        expenses_diff_cents=cur_prev.expenses - prior_actual.expenses,
                        result_diff_cents=cur_prev.result - prior_actual.result,
                    )
                )

        # 2. Plan previous-year result columns against this year's accounts (in whole euros).
        acc_actual = eur_totals.get(ColumnKey(kind="result", fiscal_year=fiscal_year))
        if acc_actual is None:
            continue
        for plan in released_plans:
            plan_actual = plan.totals.get(ColumnKey(kind="result", fiscal_year=fiscal_year))
            if plan_actual is None:
                continue
            plan_checks.append(
                PlanComparisonCheck(
                    fiscal_year=fiscal_year,
                    plan_year=plan.plan_year,
                    plan_sha256=plan.document_sha256,
                    income_diff_eur=plan_actual.income - acc_actual.income,
                    expenses_diff_eur=plan_actual.expenses - acc_actual.expenses,
                    result_diff_eur=plan_actual.result - acc_actual.result,
                )
            )

    return AccountsReleaseChecks(
        previous_year=tuple(prev_checks),
        plan_comparisons=tuple(plan_checks),
    )


@dataclass(frozen=True)
class _LoadedPlan:
    load_id: int
    document_id: int
    area_id: int
    plan_year: int
    kind: str
    title: str
    official_url: str
    sha256: str
    pages: int | None
    fetched_at: datetime
    parser_version: str | None = None
    supplement: int | None = None
    amends_load_id: int | None = None
    source_date: date | None = None
    skipped_pages: tuple[dict[str, Any], ...] = ()
    outlined_pages: tuple[int, ...] = ()
    tax_overview_unreadable: tuple[dict[str, Any], ...] = ()
    schedules_unreadable: tuple[dict[str, Any], ...] = ()
    diagnostics_recorded: bool = True
    schedules_recorded: bool = True
    source_lines: int | None = None


@dataclass(frozen=True)
class _LoadedUnit:
    unit_id: int
    slug: str
    level: str
    key: str | None
    code: str | None
    name: str
    parent_id: int | None


@dataclass(frozen=True)
class _LoadedTable:
    table_id: int
    unit_id: int
    statement: str
    part: int
    check_status: str
    check_notes: str | None
    pages: tuple[int, ...] = ()
    source_lines: tuple[int, ...] = ()
    form_free: bool = False


@dataclass(frozen=True)
class _TableOverride:
    unit_slug: str
    part: int
    check_status: str
    statement: str = ""
    amended_lines: tuple[TableLine, ...] | None = None


@dataclass(frozen=True)
class _EvaluatedPlan:
    loaded: _LoadedPlan
    tree: PlanTree
    published_unit_slugs: frozenset[str]
    candidate_table_ids: tuple[int, ...]
    summary: PlanReleaseSummary
    accounts_cents_totals: Mapping[ColumnKey, ResultTotals] | None = None
    table_overrides: Mapping[int, _TableOverride] = field(default_factory=dict)
    assigned_codes_by_slug: Mapping[str, str] = field(default_factory=dict)
    moved_by_slug: Mapping[str, tuple[int, str]] = field(default_factory=dict)
    building_for_by_slug: Mapping[str, str] = field(default_factory=dict)
    supplemented_tables: tuple[PlanTableState, ...] | None = None
    dropped_item_cells: tuple[DroppedItemCell, ...] = ()
    supplement_overall_cells: tuple[SupplementOverallCell, ...] = ()


def _published_unit_slugs(tree: PlanTree, released_unit_slugs: set[str]) -> frozenset[str]:
    """Return every unit slug to publish: units with figures, units with any released table, and their tree ancestors."""
    selected = set(tree.has_figures) | released_unit_slugs
    for slug in list(selected):
        ancestor = tree.parent[slug]
        while ancestor is not None and ancestor not in selected:
            selected.add(ancestor)
            ancestor = tree.parent[ancestor]
    return frozenset(selected)


def render_license_text(
    *,
    label: str,
    licence: str,
    area_name: str,
    ars: str,
    project_name: str | None = None,
) -> str:
    """Render ``LICENSE.txt`` with CC BY 4.0 terms and two-part attribution guidance."""
    project_label = project_name or DEFAULT_PROJECT_NAME
    return _render_shared_license_text(
        dataset_id=DATASET_ID,
        label=label,
        licence=licence,
        source_credit=(
            f"Source of the figures: {area_name} (ARS {ars}), publisher of the official\n"
            "   budget documents listed in documents.csv (each entry names the publisher's\n"
            "   official URL and the SHA-256 of the file that was read; original documents\n"
            "   are not redistributed in this release)."
        ),
        processor_credit=(
            f"Read and checked by: {project_label}, which extracted the structured\n"
            "   tables from the official budget plans and verified their totals."
        ),
        suggested_attribution=(
            f"Budget figures: {area_name} (official budget plans); structured dataset\n"
            f"read and checked by {project_label}, release {label}, {licence}."
        ),
    )


def _load_published_table_specs(
    spec_tables_dir: Path | None,
) -> dict[str, TableSpec]:
    expected_columns_by_resource: dict[str, tuple[str, ...]] = {
        "amounts": AMOUNTS_COLUMNS,
        "units": UNITS_COLUMNS,
        "documents": DOCUMENTS_COLUMNS,
    }
    try:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir)
        specs: dict[str, TableSpec] = {}
        for resource_name, _csv_name, spec_filename in PUBLISHED_TABLES:
            spec = load_table_spec(tables_dir / spec_filename)
            spec_columns = tuple(col.name for col in spec.columns)
            expected = expected_columns_by_resource[resource_name]
            if spec_columns != expected:
                msg = (
                    f"Table declaration {spec_filename} columns {spec_columns} "
                    f"do not match export columns {expected}"
                )
                raise ReleaseError(msg)
            specs[resource_name] = spec
    except ReleaseError:
        raise
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise ReleaseError(str(exc)) from exc
    return specs


def _populate_release_dir(
    target_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    held_back_supplements: Sequence[HeldBackSupplement] = (),
    refiled: Sequence[RefiledTable] = (),
    amended: Sequence[AmendedCell] = (),
    zeroed_tables: Sequence[ZeroedTable] = (),
    assigned: Sequence[AssignedCode] = (),
    supplements: Sequence[AppliedSupplement] = (),
    supplement_units: Sequence[AppliedSupplementUnit] = (),
    tax_overview_rows: Sequence[Sequence[Any]] = (),
    tax_overview_corrections: Sequence[TaxOverviewCorrectionRecord] = (),
    tax_overview_accounts_diffs: Sequence[TaxOverviewAccountsDiff] = (),
    tax_overview_unreadable: Sequence[Mapping[str, Any]] = (),
    schedule_tables_rows: Sequence[Sequence[Any]] = (),
    schedules_rows: Sequence[Sequence[Any]] = (),
    schedule_checks_rows: Sequence[Sequence[Any]] = (),
    schedules_unreadable: Sequence[Mapping[str, Any]] = (),
    account_figures: Sequence[AccountFiguresSummary] = (),
    skipped_pages: Sequence[Mapping[str, Any]] = (),
    outlined_pages: Sequence[Mapping[str, Any]] = (),
    tax_overview_omitted: Sequence[Mapping[str, Any]] = (),
    spec_tables_dir: Path | None = None,
) -> None:
    table_specs = _load_published_table_specs(spec_tables_dir)
    released_utc = ensure_utc(released_at)

    write_csv(
        target_dir / "amounts.csv", AMOUNTS_COLUMNS, amounts_rows, spec=table_specs["amounts"]
    )
    write_csv(target_dir / "units.csv", UNITS_COLUMNS, units_rows, spec=table_specs["units"])
    write_csv(
        target_dir / "documents.csv",
        DOCUMENTS_COLUMNS,
        documents_rows,
        spec=table_specs["documents"],
    )
    tax_spec: TableSpec | None = None
    schedule_tables_spec: TableSpec | None = None
    schedules_spec: TableSpec | None = None
    schedule_checks_spec: TableSpec | None = None
    if tax_overview_rows or schedule_tables_rows or schedules_rows or schedule_checks_rows:
        tables_dir = resolve_spec_tables_dir(spec_tables_dir)
        if tax_overview_rows:
            tax_spec = load_table_spec(tables_dir / "published.haushalt_tax_overview.yaml")
            write_csv(
                target_dir / "tax_overview.csv",
                TAX_OVERVIEW_COLUMNS,
                tax_overview_rows,
                spec=tax_spec,
            )
        if schedule_tables_rows:
            schedule_tables_spec = load_table_spec(tables_dir / "published.haushalt_schedule.yaml")
            write_csv(
                target_dir / "schedule_tables.csv",
                SCHEDULE_TABLES_CSV_COLUMNS,
                schedule_tables_rows,
                spec=schedule_tables_spec,
            )
        if schedules_rows:
            schedules_spec = load_table_spec(tables_dir / "published.haushalt_schedule_amount.yaml")
            write_csv(
                target_dir / "schedules.csv",
                SCHEDULES_CSV_COLUMNS,
                schedules_rows,
                spec=schedules_spec,
            )
        if schedule_checks_rows:
            schedule_checks_spec = load_table_spec(
                tables_dir / "published.haushalt_schedule_check.yaml"
            )
            write_csv(
                target_dir / "schedule_checks.csv",
                SCHEDULE_CHECKS_CSV_COLUMNS,
                schedule_checks_rows,
                spec=schedule_checks_spec,
            )

    write_amounts_parquet(
        target_dir / "amounts.parquet",
        table_specs["amounts"],
        AMOUNTS_COLUMNS,
        amounts_rows,
    )

    license_text = render_license_text(
        label=label,
        licence=licence,
        area_name=area_name,
        ars=ars,
        project_name=project_name,
    )
    (target_dir / "LICENSE.txt").write_text(license_text, encoding="utf-8", newline="\n")

    csv_resources: list[tuple[str, str, TableSpec, int, str]] = []
    for resource_name, csv_filename, _spec_filename in PUBLISHED_TABLES:
        csv_bytes, csv_digest = file_digest_and_size(target_dir / csv_filename)
        csv_resources.append(
            (resource_name, csv_filename, table_specs[resource_name], csv_bytes, csv_digest)
        )
    if tax_overview_rows:
        assert tax_spec is not None
        tax_bytes, tax_digest = file_digest_and_size(target_dir / "tax_overview.csv")
        csv_resources.append(("tax_overview", "tax_overview.csv", tax_spec, tax_bytes, tax_digest))
    if schedule_tables_rows:
        assert schedule_tables_spec is not None
        st_bytes, st_digest = file_digest_and_size(target_dir / "schedule_tables.csv")
        csv_resources.append(
            (
                "schedule_tables",
                "schedule_tables.csv",
                schedule_tables_spec,
                st_bytes,
                st_digest,
            )
        )
    if schedules_rows:
        assert schedules_spec is not None
        s_bytes, s_digest = file_digest_and_size(target_dir / "schedules.csv")
        csv_resources.append(("schedules", "schedules.csv", schedules_spec, s_bytes, s_digest))
    if schedule_checks_rows:
        assert schedule_checks_spec is not None
        sc_bytes, sc_digest = file_digest_and_size(target_dir / "schedule_checks.csv")
        csv_resources.append(
            (
                "schedule_checks",
                "schedule_checks.csv",
                schedule_checks_spec,
                sc_bytes,
                sc_digest,
            )
        )

    licence_title, licence_url = license_title_and_url(licence)
    datapackage = build_datapackage(
        dataset_name=DATASET_ID,
        version=label,
        released_at=released_utc,
        licence_id=licence,
        licence_title=licence_title,
        licence_url=licence_url,
        resources=csv_resources,
    )
    write_datapackage(target_dir / "datapackage.json", datapackage)

    manifest_file_names = [
        "LICENSE.txt",
        "amounts.csv",
        "amounts.parquet",
        "datapackage.json",
        "documents.csv",
        "units.csv",
    ]
    if tax_overview_rows:
        manifest_file_names.append("tax_overview.csv")
    if schedule_tables_rows:
        manifest_file_names.append("schedule_tables.csv")
    if schedules_rows:
        manifest_file_names.append("schedules.csv")
    if schedule_checks_rows:
        manifest_file_names.append("schedule_checks.csv")
    file_entries = build_manifest_files(target_dir, tuple(sorted(manifest_file_names)))

    ordered_held_back = sorted(
        held_back,
        key=lambda item: (item.plan_year or 0, item.unit_slug, item.statement, item.part),
    )
    ordered_held_back_supplements = sorted(
        held_back_supplements,
        key=lambda item: (item.plan_year, item.supplement),
    )
    manifest_extra: dict[str, Any] = {
        "held_back": [
            *(item.to_manifest_dict() for item in ordered_held_back),
            *(item.to_manifest_dict() for item in ordered_held_back_supplements),
        ],
    }
    if refiled:
        ordered_refiled = sorted(
            refiled,
            key=lambda item: (item.plan_year, item.page, item.statement),
        )
        manifest_extra["refiled"] = [item.to_manifest_dict() for item in ordered_refiled]
    if amended:
        ordered_amended = sorted(
            amended,
            key=lambda item: (
                item.plan_year,
                item.unit_slug,
                item.statement,
                item.part,
                item.page,
                item.row,
                item.item or "",
                item.column,
            ),
        )
        manifest_extra["amended"] = [item.to_manifest_dict() for item in ordered_amended]
    if assigned:
        ordered_assigned = sorted(
            assigned,
            key=lambda item: (item.plan_year, item.unit_slug),
        )
        manifest_extra["assigned"] = [item.to_manifest_dict() for item in ordered_assigned]
    if supplements:
        ordered_supplements = sorted(
            supplements,
            key=lambda item: (item.plan_year, item.supplement),
        )
        manifest_extra["supplements"] = [item.to_manifest_dict() for item in ordered_supplements]
    if supplement_units:
        ordered_supplement_units = sorted(
            supplement_units,
            key=lambda item: (
                item.plan_year,
                item.supplement,
                item.supp_slug,
                item.statement or "",
            ),
        )
        manifest_extra["supplement_units"] = [
            item.to_manifest_dict() for item in ordered_supplement_units
        ]
    if tax_overview_corrections:
        manifest_extra["tax_overview_corrections"] = [
            item.to_manifest_dict() for item in tax_overview_corrections
        ]
    if tax_overview_accounts_diffs:
        manifest_extra["tax_overview_accounts_diffs"] = [
            item.to_manifest_dict() for item in tax_overview_accounts_diffs
        ]
    if zeroed_tables:
        ordered_zeroed = sorted(
            zeroed_tables,
            key=lambda item: (item.plan_year, item.unit_slug, item.statement, item.part),
        )
        manifest_extra["zeroed_tables"] = [item.to_manifest_dict() for item in ordered_zeroed]
    if tax_overview_unreadable:
        manifest_extra["tax_overview_unreadable"] = [dict(item) for item in tax_overview_unreadable]
    if schedules_unreadable:
        manifest_extra["schedules_unreadable"] = [dict(item) for item in schedules_unreadable]
    if account_figures:
        manifest_extra["account_figures"] = [item.to_manifest_dict() for item in account_figures]
    if skipped_pages:
        manifest_extra["skipped_pages"] = [dict(item) for item in skipped_pages]
    if outlined_pages:
        manifest_extra["outlined_pages"] = [dict(item) for item in outlined_pages]
    if tax_overview_omitted:
        manifest_extra["tax_overview_omitted"] = [dict(item) for item in tax_overview_omitted]
    write_manifest(
        target_dir / "manifest.json",
        dataset_id=DATASET_ID,
        label=label,
        released_at=released_utc,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        files=file_entries,
        extra=manifest_extra,
    )


def _stage_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    held_back_supplements: Sequence[HeldBackSupplement] = (),
    refiled: Sequence[RefiledTable] = (),
    amended: Sequence[AmendedCell] = (),
    zeroed_tables: Sequence[ZeroedTable] = (),
    assigned: Sequence[AssignedCode] = (),
    supplements: Sequence[AppliedSupplement] = (),
    supplement_units: Sequence[AppliedSupplementUnit] = (),
    tax_overview_rows: Sequence[Sequence[Any]] = (),
    tax_overview_corrections: Sequence[TaxOverviewCorrectionRecord] = (),
    tax_overview_accounts_diffs: Sequence[TaxOverviewAccountsDiff] = (),
    tax_overview_unreadable: Sequence[Mapping[str, Any]] = (),
    schedule_tables_rows: Sequence[Sequence[Any]] = (),
    schedules_rows: Sequence[Sequence[Any]] = (),
    schedule_checks_rows: Sequence[Sequence[Any]] = (),
    schedules_unreadable: Sequence[Mapping[str, Any]] = (),
    account_figures: Sequence[AccountFiguresSummary] = (),
    skipped_pages: Sequence[Mapping[str, Any]] = (),
    outlined_pages: Sequence[Mapping[str, Any]] = (),
    tax_overview_omitted: Sequence[Mapping[str, Any]] = (),
    spec_tables_dir: Path | None = None,
) -> tuple[Path, Path]:
    return stage_release_dir(
        out_dir,
        DATASET_ID,
        label,
        lambda staging_dir: _populate_release_dir(
            staging_dir,
            label=label,
            released_at=released_at,
            licence=licence,
            ars=ars,
            area_name=area_name,
            note=note,
            amounts_rows=amounts_rows,
            units_rows=units_rows,
            documents_rows=documents_rows,
            project_name=project_name,
            held_back=held_back,
            held_back_supplements=held_back_supplements,
            refiled=refiled,
            amended=amended,
            zeroed_tables=zeroed_tables,
            assigned=assigned,
            supplements=supplements,
            supplement_units=supplement_units,
            tax_overview_rows=tax_overview_rows,
            tax_overview_corrections=tax_overview_corrections,
            tax_overview_accounts_diffs=tax_overview_accounts_diffs,
            tax_overview_unreadable=tax_overview_unreadable,
            schedule_tables_rows=schedule_tables_rows,
            schedules_rows=schedules_rows,
            schedule_checks_rows=schedule_checks_rows,
            schedules_unreadable=schedules_unreadable,
            account_figures=account_figures,
            skipped_pages=skipped_pages,
            outlined_pages=outlined_pages,
            tax_overview_omitted=tax_overview_omitted,
            spec_tables_dir=spec_tables_dir,
        ),
    )


def write_release_files(
    out_dir: Path,
    *,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    project_name: str | None = None,
    held_back: Sequence[HeldBackTable] = (),
    held_back_supplements: Sequence[HeldBackSupplement] = (),
    refiled: Sequence[RefiledTable] = (),
    amended: Sequence[AmendedCell] = (),
    assigned: Sequence[AssignedCode] = (),
    supplements: Sequence[AppliedSupplement] = (),
    supplement_units: Sequence[AppliedSupplementUnit] = (),
    spec_tables_dir: Path | None = None,
) -> Path:
    """Write the release dataset files, ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json``.

    Writes ``amounts.csv``, ``amounts.parquet``, ``units.csv``, ``documents.csv``,
    ``datapackage.json``, ``LICENSE.txt`` and ``manifest.json`` into a temporary
    staging directory under ``<out_dir>/haushalt/`` and atomically renames it to
    ``<out_dir>/haushalt/<label>/``, refusing to overwrite an existing release
    directory.

    Returns:
        Path to the created release directory ``<out_dir>/haushalt/<label>``.
    """
    staging_dir, release_dir = _stage_release_files(
        out_dir,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
        amounts_rows=amounts_rows,
        units_rows=units_rows,
        documents_rows=documents_rows,
        project_name=project_name,
        held_back=held_back,
        held_back_supplements=held_back_supplements,
        refiled=refiled,
        amended=amended,
        assigned=assigned,
        supplements=supplements,
        supplement_units=supplement_units,
        spec_tables_dir=spec_tables_dir,
    )
    try:
        staging_dir.rename(release_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise
    return release_dir


def _next_release_label(cur: psycopg.Cursor[Any], release_date: str) -> str:
    return next_release_label(cur, DATASET_ID, release_date)


def _fetch_dataset_licence(cur: psycopg.Cursor[Any], instance_root: Path) -> str:
    return fetch_dataset_licence(
        cur,
        DATASET_ID,
        instance_root,
        register_command="python -m haushalt.register",
    )


def _fetch_area_name(cur: psycopg.Cursor[Any], instance: InstanceConfig) -> str:
    return fetch_area_name(cur, instance.area.ars, instance.area.name)


def _parse_optional_date(raw: Any) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        return date.fromisoformat(raw.strip()[:10])
    return None


def _parse_json_page_list(raw: Any) -> tuple[dict[str, Any], ...]:
    if raw is None:
        return ()
    parsed = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(parsed, list):
        return ()
    return tuple(dict(item) for item in parsed if isinstance(item, Mapping))


def _parse_int_list(raw: Any) -> tuple[int, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s in ("[]", "{}"):
            return ()
        if s.startswith("["):
            parsed = json.loads(s)
            return tuple(int(p) for p in parsed) if isinstance(parsed, list) else ()
        if s.startswith("{") and s.endswith("}"):
            return tuple(int(p) for p in s[1:-1].split(",") if p.strip())
        return ()
    return tuple(int(p) for p in raw)


def _row_to_loaded_plan(row: Sequence[Any]) -> _LoadedPlan:
    diagnostics_recorded = (
        len(row) > 16 and row[14] is not None and row[15] is not None and row[16] is not None
    )
    schedules_recorded = len(row) <= 18 or row[18] is not None
    return _LoadedPlan(
        load_id=int(row[0]),
        document_id=int(row[1]),
        area_id=int(row[2]),
        plan_year=int(row[3]),
        kind=str(row[4]),
        title=str(row[5]),
        official_url=str(row[6]),
        sha256=str(row[7]).strip(),
        pages=None if row[8] is None else int(row[8]),
        fetched_at=ensure_utc(row[9]),
        parser_version=None if len(row) <= 10 or row[10] is None else str(row[10]),
        supplement=None if len(row) <= 11 or row[11] is None else int(row[11]),
        amends_load_id=None if len(row) <= 12 or row[12] is None else int(row[12]),
        source_date=None if len(row) <= 13 else _parse_optional_date(row[13]),
        skipped_pages=_parse_json_page_list(row[14]) if len(row) > 14 else (),
        outlined_pages=_parse_int_list(row[15]) if len(row) > 15 else (),
        tax_overview_unreadable=_parse_json_page_list(row[16]) if len(row) > 16 else (),
        schedules_unreadable=_parse_json_page_list(row[18]) if len(row) > 18 else (),
        diagnostics_recorded=diagnostics_recorded if len(row) > 16 else True,
        schedules_recorded=schedules_recorded,
        source_lines=None if len(row) <= 17 or row[17] is None else int(row[17]),
    )


def _require_post_0039_schedule_loads(
    passing_loads: Sequence[_LoadedPlan],
    applied_supplements: Sequence[_LoadedPlan],
) -> None:
    """Refuse to cut a release when any passing load predates migration 0039."""
    stale = [
        f"load {ld.load_id} ({ld.kind} {ld.plan_year}"
        + (f" supplement {ld.supplement}" if ld.supplement is not None else "")
        + ")"
        for ld in (*passing_loads, *applied_supplements)
        if not ld.schedules_recorded
    ]
    if stale:
        msg = (
            f"Cannot cut release from loads made before migration 0039 ({', '.join(stale)}). "
            f"{SCHEDULE_CHECK_REFREEZE_HINT}"
        )
        raise ReleaseError(msg)


def _fetch_current_plans(cur: psycopg.Cursor[Any], ars: str) -> list[_LoadedPlan]:
    rows = cur.execute(
        """
        SELECT DISTINCT ON (cl.plan_year, (d.kind = 'annual_accounts'))
            cl.id,
            cl.document_id,
            cl.area_id,
            cl.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            cl.parser_version,
            cl.supplement,
            cl.amends_load_id,
            d.source_date,
            cl.skipped_pages,
            cl.outlined_pages,
            cl.tax_overview_unreadable,
            d.source_lines,
            cl.schedules_unreadable
        FROM haushalt.current_load cl
        JOIN core.area a ON a.id = cl.area_id
        JOIN core.document d ON d.id = cl.document_id
        WHERE a.ars = %s
          AND cl.supplement IS NULL
          AND NOT (cl.parser = ANY(%s))
        ORDER BY
            cl.plan_year ASC,
            (d.kind = 'annual_accounts') ASC,
            cl.loaded_at DESC,
            cl.id DESC
        """,
        (ars, list(ACCOUNT_FIGURE_READERS)),
    ).fetchall()
    return [plan for plan in (_row_to_loaded_plan(row) for row in rows) if plan.supplement is None]


def _fetch_current_supplements(cur: psycopg.Cursor[Any], ars: str) -> list[_LoadedPlan]:
    rows = cur.execute(
        """
        SELECT DISTINCT ON (cl.plan_year, cl.supplement)
            cl.id,
            cl.document_id,
            cl.area_id,
            cl.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            cl.parser_version,
            cl.supplement,
            cl.amends_load_id,
            d.source_date,
            cl.skipped_pages,
            cl.outlined_pages,
            cl.tax_overview_unreadable,
            d.source_lines,
            cl.schedules_unreadable
        FROM haushalt.current_load cl
        JOIN core.area a ON a.id = cl.area_id
        JOIN core.document d ON d.id = cl.document_id
        WHERE a.ars = %s
          AND cl.supplement IS NOT NULL
          AND NOT (cl.parser = ANY(%s))
        ORDER BY
            cl.plan_year ASC,
            cl.supplement ASC,
            cl.loaded_at DESC,
            cl.id DESC
        """,
        (ars, list(ACCOUNT_FIGURE_READERS)),
    ).fetchall()
    return [
        plan for plan in (_row_to_loaded_plan(row) for row in rows) if plan.supplement is not None
    ]


def _fetch_load_units(cur: psycopg.Cursor[Any], load_id: int) -> list[_LoadedUnit]:
    rows = cur.execute(
        """
        SELECT id, slug, level, key, code, name, parent_id
        FROM haushalt.unit
        WHERE load_id = %s
        ORDER BY id ASC
        """,
        (load_id,),
    ).fetchall()
    return [
        _LoadedUnit(
            unit_id=int(row[0]),
            slug=str(row[1]),
            level=str(row[2]),
            key=None if row[3] is None else str(row[3]),
            code=None if row[4] is None else str(row[4]),
            name=str(row[5]),
            parent_id=None if row[6] is None else int(row[6]),
        )
        for row in rows
    ]


def _fetch_load_tables(cur: psycopg.Cursor[Any], load_id: int) -> list[_LoadedTable]:
    rows = cur.execute(
        """
        SELECT id, unit_id, statement, part, check_status, check_notes, pages,
               source_lines, form_free
        FROM haushalt.plan_table
        WHERE load_id = %s
        ORDER BY unit_id ASC, statement ASC, part ASC, id ASC
        """,
        (load_id,),
    ).fetchall()
    return [
        _LoadedTable(
            table_id=int(row[0]),
            unit_id=int(row[1]),
            statement=str(row[2]),
            part=int(row[3]),
            check_status=str(row[4]),
            check_notes=None if row[5] is None else str(row[5]),
            pages=tuple(int(p) for p in row[6]) if len(row) > 6 and row[6] else (),
            source_lines=tuple(int(p) for p in row[7]) if len(row) > 7 and row[7] else (),
            form_free=bool(row[8]) if len(row) > 8 else False,
        )
        for row in rows
    ]


def _table_has_cents(cur: psycopg.Cursor[Any], table_id: int) -> bool:
    row = cur.execute(
        """
        SELECT 1
        FROM haushalt.line l
        JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = %s
          AND a.amount_cents IS NOT NULL
        LIMIT 1
        """,
        (table_id,),
    ).fetchone()
    return row is not None


def _pack_result_totals(
    by_row: Mapping[int, int],
    *,
    profile: StateProfile,
    overall: bool = False,
) -> ResultTotals:
    """Pack result summary rows for overall (Muster 1) or partial (Muster 3) statements."""
    form = profile.overall_result if overall else profile.partial_result
    return ResultTotals(
        income=by_row.get(form.income, 0),
        expenses=by_row.get(form.expenses, 0),
        result=by_row.get(form.result, 0),
    )


def _fetch_result_figures(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
    *,
    profile: StateProfile,
    overall_table_ids: Collection[int] = (),
) -> dict[int, dict[ColumnKey, ResultTotals]]:
    if not table_ids:
        return {}
    rows = cur.execute(
        """
        SELECT l.table_id, l.row_no, a.kind, a.fiscal_year, a.amount_eur
        FROM haushalt.line l
        JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = ANY(%s)
          AND l.item_no IS NULL
          AND l.row_no = ANY(%s)
        ORDER BY l.table_id ASC, a.column_no ASC, l.row_no ASC
        """,
        (list(table_ids), list(profile.all_result_summary_rows())),
    ).fetchall()

    raw_by_table: dict[int, dict[ColumnKey, dict[int, int]]] = {
        table_id: {} for table_id in table_ids
    }
    for table_id, row_no, kind, fiscal_year, amount_eur in rows:
        col = ColumnKey(
            kind=str(kind),
            fiscal_year=None if fiscal_year is None else int(fiscal_year),
        )
        raw_by_table[int(table_id)].setdefault(col, {})[int(row_no)] = int(amount_eur)

    overall_ids = frozenset(overall_table_ids)
    return {
        table_id: {
            col: _pack_result_totals(by_row, profile=profile, overall=table_id in overall_ids)
            for col, by_row in cols.items()
        }
        for table_id, cols in raw_by_table.items()
    }


def _fetch_accounts_result_figures(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
    *,
    profile: StateProfile,
) -> tuple[dict[int, dict[ColumnKey, ResultTotals]], dict[int, dict[ColumnKey, ResultTotals]]]:
    """Fetch annual accounts result totals in whole euros and exact cents."""
    if not table_ids:
        return {}, {}
    rows = cur.execute(
        """
        SELECT l.table_id, l.row_no, a.kind, a.fiscal_year, a.amount_eur, a.amount_cents
        FROM haushalt.line l
        JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = ANY(%s)
          AND l.item_no IS NULL
          AND l.row_no = ANY(%s)
        ORDER BY l.table_id ASC, a.column_no ASC, l.row_no ASC
        """,
        (list(table_ids), list(profile.accounts_result.summary_rows)),
    ).fetchall()

    eur_by_table: dict[int, dict[ColumnKey, dict[int, int]]] = {tid: {} for tid in table_ids}
    cents_by_table: dict[int, dict[ColumnKey, dict[int, int]]] = {tid: {} for tid in table_ids}
    for table_id, row_no, kind, fiscal_year, amount_eur, amount_cents in rows:
        col = ColumnKey(
            kind=str(kind),
            fiscal_year=None if fiscal_year is None else int(fiscal_year),
        )
        eur_by_table[int(table_id)].setdefault(col, {})[int(row_no)] = int(amount_eur)
        if amount_cents is not None:
            cents_by_table[int(table_id)].setdefault(col, {})[int(row_no)] = int(amount_cents)

    def _pack(
        raw: dict[int, dict[ColumnKey, dict[int, int]]],
    ) -> dict[int, dict[ColumnKey, ResultTotals]]:
        return {
            table_id: {
                col: ResultTotals(
                    income=by_row.get(profile.accounts_result.income, 0),
                    expenses=by_row.get(profile.accounts_result.expenses, 0),
                    result=by_row.get(profile.accounts_result.result, 0),
                )
                for col, by_row in cols.items()
            }
            for table_id, cols in raw.items()
        }

    return _pack(eur_by_table), _pack(cents_by_table)


def _fetch_table_lines(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
) -> dict[int, tuple[TableLine, ...]]:
    """Fetch complete lines and whole-euro amounts for the given tables."""
    if not table_ids:
        return {}
    rows = cur.execute(
        """
        SELECT
            l.table_id,
            l.id,
            l.position,
            l.row_no,
            l.item_no,
            l.breakdown,
            l.is_total,
            l.account_groups,
            l.label,
            l.page,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            l.item_kind,
            l.account,
            l.product,
            l.source_line
        FROM haushalt.line l
        LEFT JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = ANY(%s)
        ORDER BY l.table_id ASC, l.position ASC, l.id ASC, a.column_no ASC
        """,
        (list(table_ids),),
    ).fetchall()

    by_table: dict[
        int,
        list[
            tuple[
                int,
                int,
                int | None,
                str | None,
                bool | None,
                bool,
                tuple[str, ...],
                str,
                int | None,
                list[TableAmount],
                str | None,
                str | None,
                str | None,
                int | None,
            ]
        ],
    ] = {tid: [] for tid in table_ids}
    line_index: dict[tuple[int, int], list[TableAmount]] = {}
    for row in rows:
        tid = int(row[0])
        line_id = int(row[1])
        key = (tid, line_id)
        if key not in line_index:
            amounts_list: list[TableAmount] = []
            line_index[key] = amounts_list
            by_table.setdefault(tid, []).append(
                (
                    line_id,
                    int(row[2]),
                    None if row[3] is None else int(row[3]),
                    None if row[4] is None else str(row[4]),
                    None if row[5] is None else bool(row[5]),
                    bool(row[6]),
                    tuple(str(g) for g in (row[7] or ())),
                    str(row[8]),
                    None if row[9] is None else int(row[9]),
                    amounts_list,
                    None if len(row) <= 14 or row[14] is None else str(row[14]),
                    None if len(row) <= 15 or row[15] is None else str(row[15]),
                    None if len(row) <= 16 or row[16] is None else str(row[16]),
                    None if len(row) <= 17 or row[17] is None else int(row[17]),
                )
            )
        if row[10] is not None:
            line_index[key].append(
                TableAmount(
                    column_no=int(row[10]),
                    kind=str(row[11]),
                    fiscal_year=None if row[12] is None else int(row[12]),
                    amount_eur=int(row[13]),
                )
            )

    return {
        tid: tuple(
            TableLine(
                line_id=line_id,
                position=position,
                row_no=row_no,
                item_no=item_no,
                breakdown=breakdown,
                is_total=is_total,
                account_groups=account_groups,
                label=label,
                page=page,
                amounts=tuple(amounts_list),
                item_kind=item_kind,
                account=account,
                product=product,
                source_line=source_line,
            )
            for (
                line_id,
                position,
                row_no,
                item_no,
                breakdown,
                is_total,
                account_groups,
                label,
                page,
                amounts_list,
                item_kind,
                account,
                product,
                source_line,
            ) in entries
        )
        for tid, entries in by_table.items()
    }


def _result_figures_from_lines(
    lines: Sequence[TableLine],
    *,
    overall: bool,
    profile: StateProfile,
) -> dict[ColumnKey, ResultTotals]:
    """Pack result summary rows from in-memory amended table lines."""
    summary_rows = frozenset(
        profile.overall_result.summary_rows if overall else profile.partial_result.summary_rows
    )
    by_col: dict[ColumnKey, dict[int, int]] = {}
    for line in lines:
        if line.item_no is not None or line.row_no is None or line.row_no not in summary_rows:
            continue
        for amt in line.amounts:
            col = ColumnKey(kind=amt.kind, fiscal_year=amt.fiscal_year)
            by_col.setdefault(col, {})[line.row_no] = amt.amount_eur
    return {
        col: _pack_result_totals(by_row, profile=profile, overall=overall)
        for col, by_row in by_col.items()
    }


def _fetch_supplement_table_lines(
    cur: psycopg.Cursor[Any],
    table_ids: Sequence[int],
) -> dict[int, tuple[SupplementLine, ...]]:
    """Fetch complete lines and supplement amounts (with ``supplement_part``) for the given tables."""
    if not table_ids:
        return {}
    rows = cur.execute(
        """
        SELECT
            l.table_id,
            l.id,
            l.position,
            l.row_no,
            l.item_no,
            l.breakdown,
            l.is_total,
            l.account_groups,
            l.label,
            l.page,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            a.supplement_part,
            l.item_kind,
            l.account,
            l.product,
            l.source_line
        FROM haushalt.line l
        LEFT JOIN haushalt.amount a ON a.line_id = l.id
        WHERE l.table_id = ANY(%s)
        ORDER BY l.table_id ASC, l.position ASC, l.id ASC, a.column_no ASC
        """,
        (list(table_ids),),
    ).fetchall()

    by_table: dict[
        int,
        list[
            tuple[
                int,
                int | None,
                str | None,
                bool | None,
                bool,
                tuple[str, ...],
                str,
                int | None,
                list[SupplementCell],
                str | None,
                str | None,
                str | None,
                int | None,
            ]
        ],
    ] = {tid: [] for tid in table_ids}
    line_index: dict[tuple[int, int], list[SupplementCell]] = {}
    for row in rows:
        tid = int(row[0])
        line_id = int(row[1])
        key = (tid, line_id)
        if key not in line_index:
            cells_list: list[SupplementCell] = []
            line_index[key] = cells_list
            by_table.setdefault(tid, []).append(
                (
                    int(row[2]),
                    None if row[3] is None else int(row[3]),
                    None if row[4] is None else str(row[4]),
                    None if row[5] is None else bool(row[5]),
                    bool(row[6]),
                    tuple(str(g) for g in (row[7] or ())),
                    str(row[8]),
                    None if row[9] is None else int(row[9]),
                    cells_list,
                    None if len(row) <= 15 or row[15] is None else str(row[15]),
                    None if len(row) <= 16 or row[16] is None else str(row[16]),
                    None if len(row) <= 17 or row[17] is None else str(row[17]),
                    None if len(row) <= 18 or row[18] is None else int(row[18]),
                )
            )
        if row[10] is not None:
            line_index[key].append(
                SupplementCell(
                    column_no=int(row[10]),
                    kind=str(row[11]),
                    fiscal_year=None if row[12] is None else int(row[12]),
                    amount_eur=int(row[13]),
                    supplement_part=None if len(row) <= 14 or row[14] is None else str(row[14]),
                )
            )

    return {
        tid: tuple(
            SupplementLine(
                position=position,
                row_no=row_no,
                item_no=item_no,
                breakdown=breakdown,
                is_total=is_total,
                account_groups=account_groups,
                label=label,
                page=page,
                cells=tuple(cells_list),
                item_kind=item_kind,
                account=account,
                product=product,
                source_line=source_line,
            )
            for (
                position,
                row_no,
                item_no,
                breakdown,
                is_total,
                account_groups,
                label,
                page,
                cells_list,
                item_kind,
                account,
                product,
                source_line,
            ) in entries
        )
        for tid, entries in by_table.items()
    }


def _build_loaded_supplement(
    cur: psycopg.Cursor[Any],
    supp: _LoadedPlan,
) -> LoadedSupplement:
    if supp.supplement is None:
        msg = f"Supplement load {supp.load_id} has null supplement number"
        raise ReleaseError(msg)
    if supp.pages is None:
        msg = f"Supplement document {supp.sha256} for plan {supp.plan_year} has null page count"
        raise ReleaseError(msg)
    units = _fetch_load_units(cur, supp.load_id)
    tables = _fetch_load_tables(cur, supp.load_id)
    unit_by_id = {u.unit_id: u for u in units}
    lines_by_tid = _fetch_supplement_table_lines(cur, [t.table_id for t in tables])
    supp_tables = tuple(
        SupplementTable(
            table_id=t.table_id,
            unit_slug=unit_by_id[t.unit_id].slug,
            unit_level=unit_by_id[t.unit_id].level,
            unit_key=unit_by_id[t.unit_id].key,
            unit_code=unit_by_id[t.unit_id].code,
            unit_name=unit_by_id[t.unit_id].name,
            statement=t.statement,
            part=t.part,
            check_status=t.check_status,
            check_notes=t.check_notes,
            pages=t.pages,
            lines=lines_by_tid.get(t.table_id, ()),
        )
        for t in tables
    )
    return LoadedSupplement(
        load_id=supp.load_id,
        document_id=supp.document_id,
        plan_year=supp.plan_year,
        supplement=supp.supplement,
        title=supp.title,
        official_url=supp.official_url,
        sha256=supp.sha256,
        pages=supp.pages or 0,
        fetched_at=supp.fetched_at,
        source_date=supp.source_date,
        tables=supp_tables,
        amends_load_id=supp.amends_load_id,
        skipped_pages=supp.skipped_pages,
        outlined_pages=supp.outlined_pages,
        tax_overview_unreadable=supp.tax_overview_unreadable,
        schedules_unreadable=supp.schedules_unreadable,
        diagnostics_recorded=supp.diagnostics_recorded,
        source_lines=supp.source_lines,
    )


def _evaluate_plans(
    cur: psycopg.Cursor[Any],
    plans: Sequence[_LoadedPlan],
    instance: InstanceConfig,
    hold_backs: Sequence[HoldBack],
    refiles: Sequence[Refile] = (),
    amends: Sequence[Amend] = (),
    assigns: Sequence[Assign] = (),
    supplements: Sequence[_LoadedPlan] = (),
    supplement_units: Sequence[SupplementUnit] = (),
    zero_tables: Sequence[ZeroTable] = (),
) -> list[_EvaluatedPlan]:
    units_by_load: dict[int, list[_LoadedUnit]] = {}
    tables_by_load: dict[int, list[_LoadedTable]] = {}
    all_raw_refs: list[TableRef] = []
    all_unit_refs: list[UnitRef] = []
    unit_ref_index_by_load_slug: dict[tuple[int, str], int] = {}
    raw_ref_index_by_table_id: dict[int, int] = {}

    for plan in plans:
        units = _fetch_load_units(cur, plan.load_id)
        tables = _fetch_load_tables(cur, plan.load_id)
        units_by_load[plan.load_id] = units
        tables_by_load[plan.load_id] = tables
        unit_by_id = {unit.unit_id: unit for unit in units}
        for unit in units:
            unit_ref_index_by_load_slug[(plan.load_id, unit.slug)] = len(all_unit_refs)
            all_unit_refs.append(
                UnitRef(
                    plan_year=plan.plan_year,
                    level=unit.level,
                    key=unit.key,
                    slug=unit.slug,
                    load_id=plan.load_id,
                    kind=plan.kind,
                    code=unit.code,
                    name=unit.name,
                )
            )
        for table in tables:
            unit = unit_by_id[table.unit_id]
            raw_ref_index_by_table_id[table.table_id] = len(all_raw_refs)
            all_raw_refs.append(
                TableRef(
                    plan_year=plan.plan_year,
                    level=unit.level,
                    key=unit.key,
                    statement=table.statement,
                    slug=unit.slug,
                    pages=table.pages,
                    load_id=plan.load_id,
                    kind=plan.kind,
                )
            )

    # Validates every refile, assign, moved-unit and building-relation entry
    # against all loaded tables and units; raises CorrectionsError /
    # InstanceConfigError if invalid or unmatched.
    matched_refiles = match_refiles(all_raw_refs, all_unit_refs, refiles)
    matched_assigns = match_assigns(
        all_unit_refs,
        assigns,
        key_levels=instance.framework.key_levels,
        profile=instance.profile,
    )
    assigned_code_by_load_slug: dict[tuple[int, str], str] = {
        (load_id, all_unit_refs[idx].slug): entry.code
        for idx, entry in matched_assigns.items()
        if (load_id := all_unit_refs[idx].load_id) is not None
    }
    matched_moves_res = match_unit_moves(
        all_unit_refs,
        instance.units.moved,
        moved_note=instance.framework.moved_note,
    )
    matched_buildings_res = match_unit_buildings(all_unit_refs, instance.units.buildings)
    matched_moves = matched_moves_res.by_index
    matched_buildings = matched_buildings_res.by_index
    plan_warnings_by_year: dict[int, list[str]] = {}
    for warn_year, warn_msg in (*matched_moves_res.warnings, *matched_buildings_res.warnings):
        plan_warnings_by_year.setdefault(warn_year, []).append(warn_msg)

    # Apply refiles to tables before amends, hold-back matching and structure checks.
    effective_tables_by_load: dict[int, list[_LoadedTable]] = {}
    refiled_records_by_load: dict[int, list[RefiledTable]] = {}
    table_overrides_by_load: dict[int, dict[int, _TableOverride]] = {}
    refiled_table_ids: set[int] = set()
    all_effective_refs: list[TableRef] = []
    eff_ref_index_by_table_id: dict[int, int] = {}

    for plan in plans:
        units = units_by_load[plan.load_id]
        tables = tables_by_load[plan.load_id]
        unit_by_id = {unit.unit_id: unit for unit in units}
        unit_by_slug = {unit.slug: unit for unit in units}

        refiled_drafts: list[tuple[int, RefiledTable]] = []
        moved: list[tuple[_LoadedTable, _LoadedTable]] = []
        for table in tables:
            raw_idx = raw_ref_index_by_table_id[table.table_id]
            refile_match = matched_refiles.get(raw_idx)
            if refile_match is None:
                moved.append((table, table))
                continue
            refile_entry, target_slug = refile_match
            from_unit = unit_by_id[table.unit_id]
            to_unit = unit_by_slug[target_slug]
            has_cents = False
            if (
                table.check_status == "incomplete"
                and table.check_notes
                and "computed " in table.check_notes
            ):
                has_cents = _table_has_cents(cur, table.table_id)
            eff_status = resolve_refiled_check_status(
                table.statement,
                table.check_status,
                table.check_notes,
                cents=has_cents,
                profile=instance.profile,
            )
            eff_table = _LoadedTable(
                table_id=table.table_id,
                unit_id=to_unit.unit_id,
                statement=table.statement,
                part=table.part,
                check_status=eff_status,
                check_notes=table.check_notes,
                pages=table.pages,
            )
            moved.append((table, eff_table))
            refiled_table_ids.add(table.table_id)
            from_code = assigned_code_by_load_slug.get((plan.load_id, from_unit.slug))
            if from_code is None:
                try:
                    from_code = derive_framework_code(
                        level=from_unit.level,
                        key=from_unit.key,
                        printed_code=from_unit.code,
                        key_levels=instance.framework.key_levels,
                        unit=from_unit.slug,
                        profile=instance.profile,
                    )
                except InvalidFrameworkCodeError:
                    # A refiled-away heading may carry an unfit key and needs no code at all.
                    from_code = None
            refiled_drafts.append(
                (
                    table.table_id,
                    RefiledTable(
                        plan_year=plan.plan_year,
                        page=refile_entry.page,
                        statement=table.statement,
                        from_unit_slug=from_unit.slug,
                        from_level=from_unit.level,
                        from_key=from_unit.key,
                        from_unit_name=from_unit.name,
                        to_unit_slug=to_unit.slug,
                        to_level=to_unit.level,
                        to_key=to_unit.key,
                        to_unit_name=to_unit.name,
                        reason=refile_entry.reason,
                        note=refile_entry.note,
                        part=table.part,
                        note_en=refile_entry.note_en,
                        from_code=from_code,
                        group_id=refile_entry.group,
                        group_title=refile_entry.group_title,
                        group_title_en=refile_entry.group_title_en,
                        group_reason=refile_entry.group_reason,
                        group_reason_en=refile_entry.group_reason_en,
                    ),
                )
            )

        # Re-number parts contiguously per (unit_id, statement) when any table moved in this load.
        overrides: dict[int, _TableOverride] = {}
        final_tables: list[_LoadedTable] = []
        refiled_records: list[RefiledTable] = []
        if refiled_drafts:
            by_unit_stmt: dict[tuple[int, str], list[tuple[_LoadedTable, _LoadedTable]]] = {}
            for orig, eff in moved:
                by_unit_stmt.setdefault((eff.unit_id, eff.statement), []).append((orig, eff))
            reparted_by_id: dict[int, _LoadedTable] = {}
            for group in by_unit_stmt.values():
                ordered_group = sorted(
                    group,
                    key=lambda pair: (
                        pair[1].pages[0] if pair[1].pages else 0,
                        pair[1].part,
                        pair[1].table_id,
                    ),
                )
                for new_part, (orig, eff) in enumerate(ordered_group, start=1):
                    updated = _LoadedTable(
                        table_id=eff.table_id,
                        unit_id=eff.unit_id,
                        statement=eff.statement,
                        part=new_part,
                        check_status=eff.check_status,
                        check_notes=eff.check_notes,
                        pages=eff.pages,
                    )
                    reparted_by_id[eff.table_id] = updated
                    if (
                        updated.unit_id != orig.unit_id
                        or updated.part != orig.part
                        or updated.check_status != orig.check_status
                    ):
                        overrides[eff.table_id] = _TableOverride(
                            unit_slug=unit_by_id[updated.unit_id].slug,
                            part=updated.part,
                            check_status=updated.check_status,
                        )
            final_tables = sorted(
                reparted_by_id.values(),
                key=lambda tbl: (tbl.unit_id, tbl.statement, tbl.part, tbl.table_id),
            )
            refiled_records = [
                RefiledTable(
                    plan_year=rec.plan_year,
                    page=rec.page,
                    statement=rec.statement,
                    from_unit_slug=rec.from_unit_slug,
                    from_level=rec.from_level,
                    from_key=rec.from_key,
                    from_unit_name=rec.from_unit_name,
                    to_unit_slug=rec.to_unit_slug,
                    to_level=rec.to_level,
                    to_key=rec.to_key,
                    to_unit_name=rec.to_unit_name,
                    reason=rec.reason,
                    note=rec.note,
                    part=reparted_by_id[tid].part,
                    note_en=rec.note_en,
                    from_code=rec.from_code,
                    group_id=rec.group_id,
                    group_title=rec.group_title,
                    group_title_en=rec.group_title_en,
                    group_reason=rec.group_reason,
                    group_reason_en=rec.group_reason_en,
                )
                for tid, rec in refiled_drafts
            ]
        else:
            final_tables = [eff for _orig, eff in moved]

        effective_tables_by_load[plan.load_id] = final_tables
        refiled_records_by_load[plan.load_id] = refiled_records
        table_overrides_by_load[plan.load_id] = overrides

        for table in final_tables:
            unit = unit_by_id[table.unit_id]
            eff_ref_index_by_table_id[table.table_id] = len(all_effective_refs)
            all_effective_refs.append(
                TableRef(
                    plan_year=plan.plan_year,
                    level=unit.level,
                    key=unit.key,
                    statement=table.statement,
                    slug=unit.slug,
                    pages=table.pages,
                    load_id=plan.load_id,
                    kind=plan.kind,
                )
            )

    # Validates every amend entry against effective tables; raises CorrectionsError if invalid.
    matched_amends = match_amends(
        all_effective_refs,
        amends,
        overall_level=OVERALL_PLAN_UNIT.level,
    )
    amended_records_by_load: dict[int, list[AmendedCell]] = {plan.load_id: [] for plan in plans}
    if matched_amends:
        amended_table_ids = [
            table.table_id
            for plan in plans
            for table in effective_tables_by_load[plan.load_id]
            if eff_ref_index_by_table_id[table.table_id] in matched_amends
        ]
        lines_by_table_id = _fetch_table_lines(cur, amended_table_ids)
        for plan in plans:
            units = units_by_load[plan.load_id]
            unit_by_id = {unit.unit_id: unit for unit in units}
            overrides = table_overrides_by_load[plan.load_id]
            updated_plan_tables: list[_LoadedTable] = []
            for table in effective_tables_by_load[plan.load_id]:
                eff_idx = eff_ref_index_by_table_id[table.table_id]
                table_amends = matched_amends.get(eff_idx)
                if not table_amends:
                    updated_plan_tables.append(table)
                    continue
                unit = unit_by_id[table.unit_id]
                amended_result = apply_amends_to_table(
                    statement=table.statement,
                    plan_year=plan.plan_year,
                    overall=(unit.level == OVERALL_PLAN_UNIT.level),
                    pages=table.pages,
                    check_notes=table.check_notes,
                    lines=lines_by_table_id.get(table.table_id, ()),
                    amends=table_amends,
                    refiled=(table.table_id in refiled_table_ids),
                    profile=instance.profile,
                )
                updated_table = _LoadedTable(
                    table_id=table.table_id,
                    unit_id=table.unit_id,
                    statement=table.statement,
                    part=table.part,
                    check_status=amended_result.check_status,
                    check_notes=table.check_notes,
                    pages=table.pages,
                )
                updated_plan_tables.append(updated_table)
                overrides[table.table_id] = _TableOverride(
                    unit_slug=unit.slug,
                    part=updated_table.part,
                    check_status=amended_result.check_status,
                    statement=updated_table.statement,
                    amended_lines=amended_result.lines,
                )
                for app in amended_result.applied:
                    amended_records_by_load[plan.load_id].append(
                        AmendedCell(
                            plan_year=plan.plan_year,
                            document_sha256=plan.sha256,
                            page=app.amend.page,
                            unit_slug=unit.slug,
                            unit_level=unit.level,
                            unit_key=unit.key,
                            unit_name=unit.name,
                            statement=table.statement,
                            part=updated_table.part,
                            row=app.amend.row,
                            item=app.amend.item,
                            label=app.label,
                            column=app.amend.column,
                            column_kind=app.column_kind,
                            fiscal_year=app.fiscal_year,
                            printed=app.amend.printed,
                            corrected=app.amend.corrected,
                            note=app.amend.note,
                            note_en=app.amend.note_en,
                            group_id=app.amend.group,
                            group_title=app.amend.group_title,
                            group_title_en=app.amend.group_title_en,
                            group_reason=app.amend.group_reason,
                            group_reason_en=app.amend.group_reason_en,
                        )
                    )
            effective_tables_by_load[plan.load_id] = updated_plan_tables

    # Validates every hold_back entry against all loaded tables; raises CorrectionsError if unknown.
    matched_hold_backs = match_hold_backs(all_effective_refs, hold_backs)
    conflicting = sorted(set(matched_hold_backs) & set(matched_amends))
    if conflicting:
        details = "; ".join(
            entry.describe() for idx in conflicting for entry in matched_amends[idx]
        )
        msg = f"Table matched by both hold_back and amend entries in corrections.toml: {details}"
        raise CorrectionsError(msg)

    # Validates and proves every [[zero_table]] entry (both printed == overall and
    # parent - other non-zeroed children == 0); raises CorrectionsError on failure.
    matched_zero_tables = match_zero_tables(all_effective_refs, zero_tables)
    zero_hb_conflict = sorted(set(matched_zero_tables) & set(matched_hold_backs))
    if zero_hb_conflict:
        details = "; ".join(matched_zero_tables[idx].describe() for idx in zero_hb_conflict)
        msg = (
            f"Table matched by both hold_back and zero_table entries in corrections.toml: {details}"
        )
        raise CorrectionsError(msg)
    zero_amend_conflict = sorted(set(matched_zero_tables) & set(matched_amends))
    if zero_amend_conflict:
        details = "; ".join(matched_zero_tables[idx].describe() for idx in zero_amend_conflict)
        msg = f"Table matched by both amend and zero_table entries in corrections.toml: {details}"
        raise CorrectionsError(msg)

    zeroed_records_by_load: dict[int, list[ZeroedTable]] = {plan.load_id: [] for plan in plans}
    if matched_zero_tables:
        for plan in plans:
            units = units_by_load[plan.load_id]
            tables = effective_tables_by_load[plan.load_id]
            unit_by_id = {unit.unit_id: unit for unit in units}
            unit_by_slug = {unit.slug: unit for unit in units}
            slug_by_id_z = {unit.unit_id: unit.slug for unit in units}
            overrides = table_overrides_by_load[plan.load_id]
            plan_zero_ids = {
                table.table_id
                for table in tables
                if eff_ref_index_by_table_id[table.table_id] in matched_zero_tables
            }
            if not plan_zero_ids:
                continue

            # Derive unit hierarchy via build_plan_tree so plans without printed parent
            # headings (such as Plan 2025, where every unit has parent_id = None) resolve
            # their parent department and siblings identically to the structure check.
            effective_root_levels_z = (
                (ACCOUNTS_UNIT.level,)
                if plan.kind == "annual_accounts"
                else (*instance.root_levels, OVERALL_PLAN_UNIT.level)
            )
            derived_tree = build_plan_tree(
                [
                    PlanUnit(
                        slug=u.slug,
                        level=u.level,
                        key=u.key,
                        code=u.code,
                        name=u.name,
                        printed_parent_slug=None
                        if u.parent_id is None
                        else slug_by_id_z[u.parent_id],
                        result_figures=None,
                    )
                    for u in units
                ],
                root_levels=effective_root_levels_z,
            )

            # Index first-part table per (unit_id, statement) and overall table per statement.
            first_by_unit_stmt: dict[tuple[int, str], _LoadedTable] = {}
            overall_by_stmt: dict[str, _LoadedTable] = {}
            for table in sorted(tables, key=lambda t: (t.part, t.table_id)):
                u = unit_by_id[table.unit_id]
                first_by_unit_stmt.setdefault((table.unit_id, table.statement), table)
                if u.level == OVERALL_PLAN_UNIT.level:
                    overall_by_stmt.setdefault(table.statement, table)

            def _resolve_parent_and_siblings(
                target_unit: _LoadedUnit,
                _unit_by_id: Mapping[int, _LoadedUnit] = unit_by_id,
                _unit_by_slug: Mapping[str, _LoadedUnit] = unit_by_slug,
                _derived_tree: PlanTree = derived_tree,
                _units: Sequence[_LoadedUnit] = units,
            ) -> tuple[_LoadedUnit | None, list[_LoadedUnit]]:
                parent_slug = _derived_tree.parent.get(target_unit.slug)
                if parent_slug is not None and parent_slug in _unit_by_slug:
                    parent_u = _unit_by_slug[parent_slug]
                    sib_slugs = _derived_tree.children.get(parent_slug, ())
                    sibs = [_unit_by_slug[s] for s in sib_slugs if s in _unit_by_slug]
                    return parent_u, sibs
                if target_unit.parent_id is not None and target_unit.parent_id in _unit_by_id:
                    parent_u = _unit_by_id[target_unit.parent_id]
                    sibs = [u for u in _units if u.parent_id == target_unit.parent_id]
                    return parent_u, sibs
                return None, []

            # Determine every table id whose lines are needed for the two-half proof.
            needed_ids: set[int] = set(plan_zero_ids)
            for table in tables:
                if table.table_id not in plan_zero_ids:
                    continue
                unit = unit_by_id[table.unit_id]
                ov_tbl = overall_by_stmt.get(table.statement)
                if ov_tbl is not None:
                    needed_ids.add(ov_tbl.table_id)
                parent_u, sib_units = _resolve_parent_and_siblings(unit)
                if parent_u is not None:
                    parent_tbl = first_by_unit_stmt.get((parent_u.unit_id, table.statement))
                    if parent_tbl is not None:
                        needed_ids.add(parent_tbl.table_id)
                    for sib_u in sib_units:
                        sib_tbl = first_by_unit_stmt.get((sib_u.unit_id, table.statement))
                        if sib_tbl is None:
                            continue
                        sib_ref_idx = eff_ref_index_by_table_id[sib_tbl.table_id]
                        if (
                            sib_tbl.table_id not in plan_zero_ids
                            and sib_ref_idx not in matched_hold_backs
                        ):
                            needed_ids.add(sib_tbl.table_id)

            unfetched_ids = [
                tid
                for tid in sorted(needed_ids)
                if tid not in overrides or overrides[tid].amended_lines is None
            ]
            fetched_lines = _fetch_table_lines(cur, unfetched_ids) if unfetched_ids else {}

            def _lines_for(
                tid: int,
                _overrides: Mapping[int, _TableOverride] = overrides,
                _fetched: Mapping[int, tuple[TableLine, ...]] = fetched_lines,
            ) -> tuple[TableLine, ...]:
                ov = _overrides.get(tid)
                if ov is not None and ov.amended_lines is not None:
                    return ov.amended_lines
                return _fetched.get(tid, ())

            updated_plan_tables_zero: list[_LoadedTable] = []
            for table in tables:
                eff_idx = eff_ref_index_by_table_id[table.table_id]
                z_entry = matched_zero_tables.get(eff_idx)
                if z_entry is None:
                    updated_plan_tables_zero.append(table)
                    continue
                unit = unit_by_id[table.unit_id]
                ov_tbl = overall_by_stmt.get(table.statement)
                parent_u, sib_units = _resolve_parent_and_siblings(unit)
                parent_tbl = (
                    first_by_unit_stmt.get((parent_u.unit_id, table.statement))
                    if parent_u is not None
                    else None
                )
                sib_lines: list[tuple[TableLine, ...]] = []
                if parent_u is not None:
                    for sib_u in sib_units:
                        sib_tbl = first_by_unit_stmt.get((sib_u.unit_id, table.statement))
                        if sib_tbl is None:
                            continue
                        sib_ref_idx = eff_ref_index_by_table_id[sib_tbl.table_id]
                        if (
                            sib_tbl.table_id not in plan_zero_ids
                            and sib_ref_idx not in matched_hold_backs
                        ):
                            sib_lines.append(_lines_for(sib_tbl.table_id))
                zero_res = prove_and_zero_table(
                    entry=z_entry,
                    target_lines=_lines_for(table.table_id),
                    overall_lines=None if ov_tbl is None else _lines_for(ov_tbl.table_id),
                    parent_lines=None if parent_tbl is None else _lines_for(parent_tbl.table_id),
                    sibling_lines_list=sib_lines,
                    profile=instance.profile,
                )
                updated_tbl = _LoadedTable(
                    table_id=table.table_id,
                    unit_id=table.unit_id,
                    statement=table.statement,
                    part=table.part,
                    check_status=zero_res.check_status,
                    check_notes=table.check_notes,
                    pages=table.pages,
                )
                updated_plan_tables_zero.append(updated_tbl)
                overrides[table.table_id] = _TableOverride(
                    unit_slug=unit.slug,
                    part=updated_tbl.part,
                    check_status=zero_res.check_status,
                    statement=updated_tbl.statement,
                    amended_lines=zero_res.lines,
                )
                zeroed_records_by_load[plan.load_id].append(
                    ZeroedTable(
                        plan_year=plan.plan_year,
                        document_sha256=plan.sha256,
                        unit_slug=unit.slug,
                        unit_level=unit.level,
                        unit_key=unit.key,
                        unit_name=unit.name,
                        statement=table.statement,
                        part=updated_tbl.part,
                        pages=table.pages,
                        printed_source=z_entry.printed_source,
                        evidence_pages=z_entry.evidence_pages,
                        reason=z_entry.reason,
                        note=z_entry.note,
                        note_en=z_entry.note_en,
                        group_id=z_entry.group,
                        group_title=z_entry.group_title,
                        group_title_en=z_entry.group_title_en,
                        group_reason=z_entry.group_reason,
                        group_reason_en=z_entry.group_reason_en,
                        printed_totals=zero_res.printed_totals,
                    )
                )
            effective_tables_by_load[plan.load_id] = updated_plan_tables_zero

    effective_root_levels = (OVERALL_PLAN_UNIT.level, *instance.root_levels)

    supplements_by_year: dict[int, list[_LoadedPlan]] = {}
    for supp in supplements:
        supplements_by_year.setdefault(supp.plan_year, []).append(supp)

    evaluated: list[_EvaluatedPlan] = []
    for plan in plans:
        units = units_by_load[plan.load_id]
        tables = effective_tables_by_load[plan.load_id]
        unit_by_id = {unit.unit_id: unit for unit in units}
        slug_by_id = {unit.unit_id: unit.slug for unit in units}

        candidate_tables: list[_LoadedTable] = []
        held_back_records: list[HeldBackTable] = []
        unreviewed_held_back_overall_result: list[_LoadedTable] = []

        for table in tables:
            unit = unit_by_id[table.unit_id]
            ref_idx = eff_ref_index_by_table_id[table.table_id]
            hb_entries = matched_hold_backs.get(ref_idx)
            if hb_entries:
                reason = "; ".join(entry.reason for entry in hb_entries)
                note_en_parts = [entry.note_en for entry in hb_entries if entry.note_en is not None]
                note_en = "; ".join(note_en_parts) if note_en_parts else None
                held_back_records.append(
                    HeldBackTable(
                        unit_slug=unit.slug,
                        level=unit.level,
                        key=unit.key,
                        statement=table.statement,
                        part=table.part,
                        reason=reason,
                        plan_year=plan.plan_year,
                        unit_name=unit.name,
                        note_en=note_en,
                    )
                )
                continue
            if table.check_status not in ALLOWED_CHECK_STATUSES:
                reason = (
                    f"check {table.check_status} ({table.check_notes})"
                    if table.check_notes
                    else f"check {table.check_status}"
                )
                held_back_records.append(
                    HeldBackTable(
                        unit_slug=unit.slug,
                        level=unit.level,
                        key=unit.key,
                        statement=table.statement,
                        part=table.part,
                        reason=reason,
                        plan_year=plan.plan_year,
                        unit_name=unit.name,
                    )
                )
                if (
                    plan.kind != "annual_accounts"
                    and unit.level == OVERALL_PLAN_UNIT.level
                    and table.statement == "result"
                ):
                    unreviewed_held_back_overall_result.append(table)
                continue
            candidate_tables.append(table)

        # First candidate result table (lowest part) per unit provides headline totals.
        # Unreviewed held-back overall result tables are also inspected by check_structure
        # (never published in candidate_tables) so a failed check in another column cannot
        # silently suppress a plan-year overall-vs-leaves mismatch.
        primary_result_table_by_unit: dict[int, int] = {}
        for table in candidate_tables:
            if table.statement == "result" and table.unit_id not in primary_result_table_by_unit:
                primary_result_table_by_unit[table.unit_id] = table.table_id
        for table in unreviewed_held_back_overall_result:
            if table.unit_id not in primary_result_table_by_unit:
                primary_result_table_by_unit[table.unit_id] = table.table_id

        if plan.kind == "annual_accounts":
            eur_by_table, cents_by_table = _fetch_accounts_result_figures(
                cur,
                list(primary_result_table_by_unit.values()),
                profile=instance.profile,
            )
            figures_by_table = eur_by_table
            primary_tid = next(iter(primary_result_table_by_unit.values()), None)
            accounts_cents: Mapping[ColumnKey, ResultTotals] | None = (
                cents_by_table.get(primary_tid, {}) if primary_tid is not None else None
            )
        else:
            overall_result_table_ids = frozenset(
                table_id
                for unit_id, table_id in primary_result_table_by_unit.items()
                if unit_by_id[unit_id].level == OVERALL_PLAN_UNIT.level
            )
            plan_overrides = table_overrides_by_load[plan.load_id]
            plain_result_ids = [
                table_id
                for table_id in primary_result_table_by_unit.values()
                if (
                    table_id not in plan_overrides or plan_overrides[table_id].amended_lines is None
                )
            ]
            figures_by_table = _fetch_result_figures(
                cur,
                plain_result_ids,
                profile=instance.profile,
                overall_table_ids=overall_result_table_ids,
            )
            for table_id in primary_result_table_by_unit.values():
                override = plan_overrides.get(table_id)
                if override is not None and override.amended_lines is not None:
                    figures_by_table[table_id] = _result_figures_from_lines(
                        override.amended_lines,
                        overall=table_id in overall_result_table_ids,
                        profile=instance.profile,
                    )
            accounts_cents = None

        plan_units = [
            PlanUnit(
                slug=unit.slug,
                level=unit.level,
                key=unit.key,
                code=unit.code,
                name=unit.name,
                printed_parent_slug=None if unit.parent_id is None else slug_by_id[unit.parent_id],
                result_figures=figures_by_table[primary_result_table_by_unit[unit.unit_id]]
                if unit.unit_id in primary_result_table_by_unit
                else None,
            )
            for unit in units
        ]

        tree = build_plan_tree(plan_units, root_levels=effective_root_levels)
        if plan.kind == "annual_accounts":
            mismatches: tuple[UnitMismatch, ...] = ()
            totals = (
                figures_by_table.get(next(iter(primary_result_table_by_unit.values())), {})
                if primary_result_table_by_unit
                else {}
            )
            plan_year_total = totals.get(ColumnKey(kind="result", fiscal_year=plan.plan_year))
        else:
            mismatches = check_structure(tree, plan.plan_year)
            totals = plan_totals(tree)
            plan_year_total = totals.get(ColumnKey(kind="plan", fiscal_year=plan.plan_year))
        released_table_unit_slugs = {slug_by_id[table.unit_id] for table in candidate_tables}
        published_slugs = _published_unit_slugs(tree, released_table_unit_slugs)

        leaf_slugs = frozenset(tree.leaves)
        assigned_by_slug: dict[str, str] = {}
        assigned_records: list[AssignedCode] = []
        for unit in units:
            ref_idx = unit_ref_index_by_load_slug[(plan.load_id, unit.slug)]
            assign_entry = matched_assigns.get(ref_idx)
            if assign_entry is None:
                continue
            repairs_unfit_code = False
            try:
                derive_framework_code(
                    level=unit.level,
                    key=unit.key,
                    printed_code=unit.code,
                    key_levels=instance.framework.key_levels,
                    unit=unit.slug,
                    profile=instance.profile,
                )
            except InvalidFrameworkCodeError:
                repairs_unfit_code = True
            if not repairs_unfit_code:
                if unit.slug not in published_slugs:
                    msg = (
                        "Invalid assign entry in corrections.toml "
                        f"(unit {unit.slug!r} has no released tables in plan {plan.plan_year}): "
                        f"{assign_entry.describe()}"
                    )
                    raise CorrectionsError(msg)
                if unit.slug not in leaf_slugs:
                    if tree.leaves_by_unit[unit.slug]:
                        msg = (
                            "Invalid assign entry in corrections.toml "
                            f"(unit {unit.slug!r} is not a leaf in plan {plan.plan_year}; "
                            "assign its leaf unit(s) instead): "
                            f"{assign_entry.describe()}"
                        )
                    else:
                        msg = (
                            "Invalid assign entry in corrections.toml "
                            f"(unit {unit.slug!r} has no released result table in plan "
                            f"{plan.plan_year} and is not a task-lens leaf): "
                            f"{assign_entry.describe()}"
                        )
                    raise CorrectionsError(msg)
            assigned_by_slug[unit.slug] = assign_entry.code
            assigned_records.append(
                AssignedCode(
                    plan_year=plan.plan_year,
                    unit_slug=unit.slug,
                    unit_level=unit.level,
                    unit_key=unit.key,
                    unit_name=unit.name,
                    code=assign_entry.code,
                    reason=assign_entry.reason,
                    note_en=assign_entry.note_en,
                )
            )
        assigned_records.sort(key=lambda item: item.unit_slug)

        moved_by_slug: dict[str, tuple[int, str]] = {}
        explicit_move_slugs: set[str] = set()
        building_for_by_slug: dict[str, str] = {}
        plan_warnings = plan_warnings_by_year.setdefault(plan.plan_year, [])
        for unit in units:
            ref_idx = unit_ref_index_by_load_slug[(plan.load_id, unit.slug)]
            move_match = matched_moves.get(ref_idx)
            if move_match is not None:
                if unit.slug not in published_slugs:
                    if move_match.explicit:
                        msg = (
                            "Unknown units.moved entry in instance.toml "
                            f"(unit {unit.slug!r} has no released tables in plan {plan.plan_year}): "
                            f"plan_year={plan.plan_year}, slug={unit.slug!r}, "
                            f"moved_to={move_match.year}:{move_match.key!r}"
                        )
                        raise InstanceConfigError(msg)
                else:
                    moved_by_slug[unit.slug] = (move_match.year, move_match.key)
                    if move_match.explicit:
                        explicit_move_slugs.add(unit.slug)
            building_entry = matched_buildings.get(ref_idx)
            if building_entry is not None:
                is_start_year = plan.plan_year == building_entry.from_plan_year
                if unit.slug not in published_slugs:
                    if is_start_year:
                        msg = (
                            "Unknown units.buildings entry in instance.toml "
                            f"(building_slug {unit.slug!r} has no released tables in plan "
                            f"{plan.plan_year}): {building_entry.describe()}"
                        )
                        raise InstanceConfigError(msg)
                    warn_msg = (
                        f"Inherited units.buildings entry ({building_entry.describe()}) skipped "
                        f"in plan {plan.plan_year}: building_slug {unit.slug!r} has no released "
                        "tables"
                    )
                    logging.getLogger(__name__).warning("%s", warn_msg)
                    plan_warnings.append(warn_msg)
                    continue
                if building_entry.task_slug not in published_slugs:
                    if is_start_year:
                        msg = (
                            "Unknown units.buildings entry in instance.toml "
                            f"(task_slug {building_entry.task_slug!r} has no released tables in "
                            f"plan {plan.plan_year}): {building_entry.describe()}"
                        )
                        raise InstanceConfigError(msg)
                    warn_msg = (
                        f"Inherited units.buildings entry ({building_entry.describe()}) skipped "
                        f"in plan {plan.plan_year}: task_slug {building_entry.task_slug!r} has "
                        "no released tables"
                    )
                    logging.getLogger(__name__).warning("%s", warn_msg)
                    plan_warnings.append(warn_msg)
                    continue
                building_for_by_slug[unit.slug] = building_entry.task_slug

        has_loaded_overall_result = any(
            unit_by_id[table.unit_id].level == OVERALL_PLAN_UNIT.level
            and table.statement == "result"
            for table in tables
        )
        has_form_free_table = any(table.form_free for table in tables)
        stale_parser_load = (
            plan.kind != "annual_accounts"
            and not has_loaded_overall_result
            and not has_form_free_table
            and plan.pages is not None
            and _is_stale_parser_version(plan.parser_version)
        )

        if not candidate_tables:
            plan_released = False
            rejection_reason: str | None = "no releasable tables"
        elif stale_parser_load:
            plan_released = False
            min_ver = ".".join(str(p) for p in MIN_OVERALL_PLAN_PARSER_VERSION)
            rejection_reason = (
                f"stale load (parser_version {plan.parser_version} < {min_ver} "
                "lacks overall result plan; reload PDF)"
            )
        elif plan.kind != "annual_accounts" and blocks_release(mismatches, plan.plan_year):
            plan_released = False
            rejection_reason = "structure check failed"
        elif plan.kind != "annual_accounts" and unreviewed_held_back_overall_result:
            plan_released = False
            rejection_reason = "overall result plan held back"
        else:
            plan_released = True
            rejection_reason = None

        applied_supps: tuple[AppliedSupplement, ...] = ()
        held_back_supps: tuple[HeldBackSupplement, ...] = ()
        supplemented_tables: tuple[PlanTableState, ...] | None = None
        dropped_item_cells: tuple[DroppedItemCell, ...] = ()
        supplement_overall_cells: tuple[SupplementOverallCell, ...] = ()
        plan_supplements = supplements_by_year.get(plan.plan_year, [])
        if not plan_released and plan.kind != "annual_accounts" and plan_supplements:
            reason_detail = rejection_reason or "plan not released"
            held_back_supps = tuple(
                HeldBackSupplement(
                    plan_year=plan.plan_year,
                    supplement=s.supplement,
                    document_sha256=s.sha256,
                    title=s.title,
                    reason=f"base plan {plan.plan_year} was not released ({reason_detail})",
                )
                for s in sorted(plan_supplements, key=lambda x: x.supplement or 0)
                if s.supplement is not None
            )
        elif plan_released and plan.kind != "annual_accounts" and plan_supplements:
            plan_overrides = table_overrides_by_load[plan.load_id]
            plain_tids = [
                tbl.table_id
                for tbl in candidate_tables
                if (
                    tbl.table_id not in plan_overrides
                    or plan_overrides[tbl.table_id].amended_lines is None
                )
            ]
            plain_lines_by_tid = _fetch_table_lines(cur, plain_tids)
            plan_table_states: list[PlanTableState] = []
            for tbl in candidate_tables:
                override = plan_overrides.get(tbl.table_id)
                eff_slug = override.unit_slug if override is not None else slug_by_id[tbl.unit_id]
                eff_part = override.part if override is not None else tbl.part
                eff_status = override.check_status if override is not None else tbl.check_status
                eff_lines = (
                    override.amended_lines
                    if override is not None and override.amended_lines is not None
                    else plain_lines_by_tid.get(tbl.table_id, ())
                )
                plan_table_states.append(
                    PlanTableState(
                        table_id=tbl.table_id,
                        unit_slug=eff_slug,
                        statement=tbl.statement,
                        part=eff_part,
                        check_status=eff_status,
                        lines=tuple(
                            PlanLineState(
                                position=ln.position,
                                row_no=ln.row_no,
                                item_no=ln.item_no,
                                breakdown=ln.breakdown,
                                is_total=ln.is_total,
                                account_groups=ln.account_groups,
                                label=ln.label,
                                page=ln.page,
                                cells=tuple(
                                    PlanCell(
                                        column_no=a.column_no,
                                        kind=a.kind,
                                        fiscal_year=a.fiscal_year,
                                        amount_eur=a.amount_eur,
                                        document_sha256=plan.sha256,
                                        page=ln.page,
                                        source_line=ln.source_line,
                                    )
                                    for a in ln.amounts
                                ),
                                item_kind=ln.item_kind,
                                account=ln.account,
                                product=ln.product,
                                source_line=ln.source_line,
                            )
                            for ln in eff_lines
                        ),
                    )
                )
            loaded_supps = tuple(_build_loaded_supplement(cur, s) for s in plan_supplements)
            plan_unit_codes = {
                slug: resolve_unit_code(unit, instance, assigned_by_slug)
                for slug, unit in tree.units.items()
                if slug in published_slugs
            }
            supp_eval = apply_supplements(
                plan_year=plan.plan_year,
                plan_sha256=plan.sha256,
                tree=tree,
                plan_unit_codes=plan_unit_codes,
                plan_tables=plan_table_states,
                supplements=loaded_supps,
                supplement_units=supplement_units,
                plan_load_id=plan.load_id,
                profile=instance.profile,
            )
            applied_supps = supp_eval.applied
            held_back_supps = supp_eval.held_back
            if applied_supps:
                supplemented_tables = supp_eval.tables_in_force
                dropped_item_cells = supp_eval.dropped_item_cells
                supplement_overall_cells = supp_eval.overall_cells
                totals = supp_eval.totals_in_force
                plan_year_total = totals.get(ColumnKey(kind="plan", fiscal_year=plan.plan_year))

        if not plan.diagnostics_recorded:
            warn_msg = (
                f"Load {plan.load_id} ({plan.kind} {plan.plan_year}) has no page or tax-overview "
                "diagnostics recorded (loaded before migration 0029); re-load to record them."
            )
            logging.getLogger(__name__).warning("%s", warn_msg)
            plan_warnings.append(warn_msg)
        for supp_load in plan_supplements:
            if not supp_load.diagnostics_recorded:
                supp_warn_msg = (
                    f"Load {supp_load.load_id} (supplement {supp_load.supplement} of "
                    f"{supp_load.plan_year}) has no page or tax-overview diagnostics recorded "
                    "(loaded before migration 0029); re-load to record them."
                )
                logging.getLogger(__name__).warning("%s", supp_warn_msg)
                plan_warnings.append(supp_warn_msg)

        summary = PlanReleaseSummary(
            plan_year=plan.plan_year,
            load_id=plan.load_id,
            document_sha256=plan.sha256,
            released=plan_released,
            units=len(published_slugs),
            tables_released=len(candidate_tables) if plan_released else 0,
            held_back_tables=tuple(held_back_records),
            structure_mismatches=mismatches,
            totals=totals,
            plan_year_totals=plan_year_total,
            rejection_reason=rejection_reason,
            kind=plan.kind,
            refiled_tables=tuple(refiled_records_by_load[plan.load_id]),
            amended_cells=tuple(amended_records_by_load[plan.load_id]),
            zeroed_tables=tuple(zeroed_records_by_load[plan.load_id]),
            assigned_codes=tuple(assigned_records),
            applied_supplements=applied_supps,
            held_back_supplements=held_back_supps,
            warnings=tuple(plan_warnings),
            skipped_pages=plan.skipped_pages,
            outlined_pages=plan.outlined_pages,
            tax_overview_unreadable=plan.tax_overview_unreadable,
            schedules_unreadable=plan.schedules_unreadable,
            diagnostics_recorded=plan.diagnostics_recorded,
        )
        evaluated.append(
            _EvaluatedPlan(
                loaded=plan,
                tree=tree,
                published_unit_slugs=published_slugs,
                candidate_table_ids=tuple(table.table_id for table in candidate_tables),
                summary=summary,
                accounts_cents_totals=accounts_cents,
                table_overrides=table_overrides_by_load[plan.load_id],
                assigned_codes_by_slug=assigned_by_slug,
                moved_by_slug=moved_by_slug,
                building_for_by_slug=building_for_by_slug,
                supplemented_tables=supplemented_tables,
                dropped_item_cells=dropped_item_cells,
                supplement_overall_cells=supplement_overall_cells,
            )
        )

    published_keys_by_year: dict[int, set[tuple[str, str]]] = {}
    for ev in evaluated:
        if ev.loaded.kind == "annual_accounts":
            continue
        keys = published_keys_by_year.setdefault(ev.loaded.plan_year, set())
        for slug in ev.published_unit_slugs:
            unit = ev.tree.units.get(slug)
            if unit is not None and unit.key:
                keys.add((unit.slug, unit.key))
    for move_entry in instance.units.moved:
        target_pairs = published_keys_by_year.get(move_entry.year)
        if target_pairs is None:
            continue
        if not any(
            key == move_entry.key
            and (move_entry.year != move_entry.plan_year or slug != move_entry.slug)
            for slug, key in target_pairs
        ):
            msg = (
                "Unknown units.moved entry in instance.toml "
                f"(destination key {move_entry.key!r} matches no released unit of plan "
                f"{move_entry.year}): {move_entry.describe()}"
            )
            raise InstanceConfigError(msg)

    # Printed move notes whose target unit exists in raw load but has no released tables
    # warn without aborting (skip duplicates already emitted by match_unit_moves).
    explicit_pairs = {(m.plan_year, m.slug) for m in instance.units.moved}
    final_evaluated: list[_EvaluatedPlan] = []
    for ev in evaluated:
        if ev.loaded.kind == "annual_accounts":
            final_evaluated.append(ev)
            continue
        extra_warnings: list[str] = []
        existing = set(ev.summary.warnings)
        for slug, (target_year, target_key) in sorted(ev.moved_by_slug.items()):
            if (ev.loaded.plan_year, slug) in explicit_pairs:
                continue
            target_pairs = published_keys_by_year.get(target_year)
            if target_pairs is None:
                continue
            if not any(
                key == target_key and (target_year != ev.loaded.plan_year or s != slug)
                for s, key in target_pairs
            ):
                unit = ev.tree.units.get(slug)
                unit_name = unit.name if unit is not None else slug
                msg = (
                    f"Printed move note on unit {unit_name!r} ({slug}, plan "
                    f"{ev.loaded.plan_year}) points to key {target_key!r} in plan {target_year}, "
                    "which matches no released unit of that plan"
                )
                if not any(slug in w and target_key in w for w in existing):
                    logging.getLogger(__name__).warning("%s", msg)
                    extra_warnings.append(msg)
        if extra_warnings:
            final_evaluated.append(
                replace(
                    ev,
                    summary=replace(ev.summary, warnings=(*ev.summary.warnings, *extra_warnings)),
                )
            )
        else:
            final_evaluated.append(ev)

    return final_evaluated


def resolve_unit_code(
    unit: PlanUnit,
    instance: InstanceConfig,
    assigned_codes_by_slug: Mapping[str, str],
) -> str | None:
    """Return the published framework code for ``unit``.

    Uses a reviewed ``[[assign]]`` entry when present for ``unit.slug``,
    falling back to :func:`derive_framework_code` for printed or key-derived
    codes.
    """
    assigned = assigned_codes_by_slug.get(unit.slug)
    if assigned is not None:
        return assigned
    return derive_framework_code(
        level=unit.level,
        key=unit.key,
        printed_code=unit.code,
        key_levels=instance.framework.key_levels,
        unit=unit.slug,
        profile=instance.profile,
    )


def _resolve_item_fields(
    item_no: str | None,
    item_kind: str | None,
    account: str | None,
    product: str | None,
    *,
    profile: StateProfile,
) -> tuple[str | None, str | None, str | None]:
    if item_kind is not None:
        return item_kind, account, product
    if item_no is not None:
        kind, acct, prod = profile.classify_item_no(item_no)
        return kind, acct, product if product is not None else prod
    return None, None, product


def _insert_published_plan(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    instance: InstanceConfig,
    evaluated: _EvaluatedPlan,
) -> None:
    loaded = evaluated.loaded
    doc_pages: int
    doc_source_lines: int | None
    if loaded.pages is not None:
        doc_pages = loaded.pages
        doc_source_lines = None
    elif loaded.source_lines is not None:
        doc_pages = 0
        doc_source_lines = loaded.source_lines
    else:
        max_sl_row = cur.execute(
            """
            SELECT MAX(l.source_line)
            FROM haushalt.plan_table pt
            JOIN haushalt.line l ON l.table_id = pt.id
            WHERE pt.load_id = %s
            """,
            (loaded.load_id,),
        ).fetchone()
        max_sl = None if max_sl_row is None or max_sl_row[0] is None else int(max_sl_row[0])
        if max_sl is None:
            msg = f"Document {loaded.sha256} for plan {loaded.plan_year} has null page count"
            raise ReleaseError(msg)
        doc_pages = 0
        doc_source_lines = max_sl

    cur.execute(
        """
        INSERT INTO published.haushalt_document (
            release_id, plan_year, kind, title, official_url,
            sha256, pages, fetched_at, tables, held_back, supplement, source_date,
            tax_overview_unreadable, skipped_pages, outlined_pages, source_lines,
            schedules_unreadable
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb)
        """,
        (
            release_id,
            loaded.plan_year,
            loaded.kind,
            loaded.title,
            loaded.official_url,
            loaded.sha256,
            doc_pages,
            loaded.fetched_at,
            len(evaluated.candidate_table_ids),
            len(evaluated.summary.held_back_tables),
            None,
            loaded.source_date,
            json.dumps(list(loaded.tax_overview_unreadable), ensure_ascii=False),
            json.dumps(list(loaded.skipped_pages), ensure_ascii=False),
            list(loaded.outlined_pages),
            doc_source_lines,
            json.dumps(list(loaded.schedules_unreadable), ensure_ascii=False),
        ),
    )
    for app_supp in evaluated.summary.applied_supplements:
        cur.execute(
            """
            INSERT INTO published.haushalt_document (
                release_id, plan_year, kind, title, official_url,
                sha256, pages, fetched_at, tables, held_back, supplement, source_date,
                tax_overview_unreadable, skipped_pages, outlined_pages, source_lines,
                schedules_unreadable
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb)
            """,
            (
                release_id,
                app_supp.plan_year,
                "supplementary_budget",
                app_supp.title,
                app_supp.official_url,
                app_supp.document_sha256,
                app_supp.pages,
                app_supp.fetched_at,
                app_supp.tables_count,
                0,
                app_supp.supplement,
                app_supp.source_date,
                json.dumps(list(app_supp.tax_overview_unreadable), ensure_ascii=False),
                json.dumps(list(app_supp.skipped_pages), ensure_ascii=False),
                list(app_supp.outlined_pages),
                app_supp.source_lines,
                json.dumps(list(app_supp.schedules_unreadable), ensure_ascii=False),
            ),
        )
    held_rows = sorted(
        {
            (held.unit_slug, held.statement, held.part): held
            for held in evaluated.summary.held_back_tables
        }.values(),
        key=lambda held: (held.unit_slug, held.statement, held.part),
    )
    if held_rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_held_back (
                release_id, plan_year, sha256, unit_slug, level, key, unit_name, statement, part,
                reason, note_en
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    loaded.plan_year,
                    loaded.sha256,
                    held.unit_slug,
                    held.level,
                    held.key,
                    held.unit_name,
                    held.statement,
                    held.part,
                    held.reason,
                    held.note_en,
                )
                for held in held_rows
            ],
        )

    correction_rows: list[tuple[Any, ...]] = []
    ordered_refiles = sorted(
        evaluated.summary.refiled_tables,
        key=lambda item: (
            item.page or 0,
            item.source_line or 0,
            item.statement,
            item.to_unit_slug,
            item.part,
        ),
    )
    ordered_amends = sorted(
        evaluated.summary.amended_cells,
        key=lambda item: (
            item.unit_slug,
            item.statement,
            item.part,
            item.page or 0,
            item.source_line or 0,
            item.row,
            item.item or "",
            item.column,
        ),
    )
    whole_budget_levels = frozenset(
        (OVERALL_PLAN_UNIT.level, ACCOUNTS_UNIT.level, *instance.root_levels)
    )
    corr_position = 0
    for ref in ordered_refiles:
        corr_position += 1
        correction_rows.append(
            (
                release_id,
                loaded.plan_year,
                loaded.sha256,
                corr_position,
                "refile",
                ref.to_unit_slug,
                ref.to_level,
                ref.to_key,
                ref.to_unit_name,
                ref.statement,
                ref.part,
                ref.page,
                ref.from_level,
                ref.from_key,
                ref.from_unit_name,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                ref.note,
                ref.note_en,
                ref.to_level in whole_budget_levels,
                ref.from_code,
                ref.from_unit_slug,
                ref.group_id,
                ref.group_title,
                ref.group_title_en,
                ref.group_reason,
                ref.group_reason_en,
                None,
                None,
                None,
                None,
                ref.source_line,
            )
        )
    for am in ordered_amends:
        corr_position += 1
        correction_rows.append(
            (
                release_id,
                loaded.plan_year,
                loaded.sha256,
                corr_position,
                "amend",
                am.unit_slug,
                am.unit_level,
                am.unit_key,
                am.unit_name,
                am.statement,
                am.part,
                am.page,
                None,
                None,
                None,
                am.row,
                am.item,
                am.label,
                am.column,
                am.fiscal_year,
                am.column_kind,
                am.printed,
                am.corrected,
                am.note,
                am.note_en,
                am.unit_level in whole_budget_levels,
                None,
                None,
                am.group_id,
                am.group_title,
                am.group_title_en,
                am.group_reason,
                am.group_reason_en,
                None,
                None,
                None,
                None,
                am.source_line,
            )
        )
    ordered_zeroed = sorted(
        evaluated.summary.zeroed_tables,
        key=lambda item: (item.unit_slug, item.statement, item.part),
    )
    for zt in ordered_zeroed:
        corr_position += 1
        correction_rows.append(
            (
                release_id,
                loaded.plan_year,
                loaded.sha256,
                corr_position,
                "zero_table",
                zt.unit_slug,
                zt.unit_level,
                zt.unit_key,
                zt.unit_name,
                zt.statement,
                zt.part,
                zt.pages[0],
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                zt.note,
                zt.note_en,
                zt.unit_level in whole_budget_levels,
                None,
                None,
                zt.group_id,
                zt.group_title,
                zt.group_title_en,
                zt.group_reason,
                zt.group_reason_en,
                list(zt.pages),
                list(zt.evidence_pages),
                zt.printed_source,
                json.dumps(list(zt.printed_totals), ensure_ascii=False),
                None,
            )
        )
    if correction_rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_correction (
                release_id, plan_year, sha256, position, kind,
                unit_slug, unit_level, unit_key, unit_name,
                statement, part, page,
                printed_level, printed_key, printed_name,
                row_no, item_no, label, column_no, fiscal_year, column_kind,
                printed_eur, corrected_eur, note, note_en,
                unit_is_whole_budget, printed_code, printed_unit_slug,
                group_id, group_title, group_title_en, group_reason, group_reason_en,
                printed_pages, evidence_pages, printed_source, printed_totals,
                source_line
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s::jsonb,
                %s
            )
            """,
            correction_rows,
        )

    unit_rows = []
    for unit in evaluated.tree.units.values():
        if unit.slug not in evaluated.published_unit_slugs:
            continue
        moved = evaluated.moved_by_slug.get(unit.slug)
        unit_rows.append(
            (
                release_id,
                loaded.plan_year,
                unit.slug,
                unit.level,
                unit.key,
                resolve_unit_code(unit, instance, evaluated.assigned_codes_by_slug),
                unit.name,
                evaluated.tree.parent[unit.slug],
                unit.level in whole_budget_levels,
                None if moved is None else moved[0],
                None if moved is None else moved[1],
                evaluated.building_for_by_slug.get(unit.slug),
            )
        )
    if unit_rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_unit
                (release_id, plan_year, slug, level, key, code, name, parent_slug,
                 is_whole_budget, moved_to_year, moved_to_key, building_for_slug)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            unit_rows,
        )

    if evaluated.supplemented_tables is not None:
        supp_amount_rows = [
            (
                release_id,
                ars,
                loaded.plan_year,
                tbl.statement,
                tbl.unit_slug,
                tbl.part,
                line.position,
                line.row_no,
                line.item_no,
                line.breakdown,
                line.is_total,
                list(line.account_groups),
                line.label,
                cell.column_no,
                cell.kind,
                cell.fiscal_year,
                cell.amount_eur,
                tbl.check_status,
                cell.document_sha256,
                cell.page,
                cell.supplement,
                cell.replaced_amount_eur,
                cell.replaced_document_sha256,
                cell.replaced_page,
                cell.supplement_derived,
                *_resolve_item_fields(
                    line.item_no,
                    line.item_kind,
                    line.account,
                    line.product,
                    profile=instance.profile,
                ),
                cell.source_line,
                cell.replaced_source_line,
            )
            for tbl in sorted(
                evaluated.supplemented_tables,
                key=lambda t: (t.statement, t.unit_slug, t.part),
            )
            for line in sorted(tbl.lines, key=lambda ln: ln.position)
            for cell in sorted(line.cells, key=lambda c: c.column_no)
        ]
        if supp_amount_rows:
            cur.executemany(
                """
                INSERT INTO published.haushalt_amount (
                    release_id,
                    ars,
                    plan_year,
                    statement,
                    unit_slug,
                    part,
                    position,
                    row_no,
                    item_no,
                    breakdown,
                    is_total,
                    account_groups,
                    label,
                    column_no,
                    kind,
                    fiscal_year,
                    amount_eur,
                    check_status,
                    document_sha256,
                    page,
                    supplement,
                    replaced_amount_eur,
                    replaced_document_sha256,
                    replaced_page,
                    supplement_derived,
                    item_kind,
                    account,
                    product,
                    source_line,
                    replaced_source_line
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                supp_amount_rows,
            )
        if evaluated.dropped_item_cells:
            dropped_rows = [
                (
                    release_id,
                    ars,
                    loaded.plan_year,
                    d.statement,
                    d.unit_slug,
                    d.part,
                    d.position,
                    d.row_no,
                    d.item_no,
                    d.breakdown,
                    d.is_total,
                    list(d.account_groups),
                    d.label,
                    d.column_no,
                    d.kind,
                    d.fiscal_year,
                    d.amount_eur,
                    d.check_status,
                    d.document_sha256,
                    d.page,
                    d.supplement,
                    d.supplement_document_sha256,
                    d.supplement_page,
                    *_resolve_item_fields(
                        d.item_no,
                        d.item_kind,
                        d.account,
                        d.product,
                        profile=instance.profile,
                    ),
                    d.source_line,
                    d.supplement_source_line,
                )
                for d in sorted(
                    evaluated.dropped_item_cells,
                    key=lambda x: (x.statement, x.unit_slug, x.part, x.position, x.column_no),
                )
            ]
            cur.executemany(
                """
                INSERT INTO published.haushalt_dropped_item (
                    release_id,
                    ars,
                    plan_year,
                    statement,
                    unit_slug,
                    part,
                    position,
                    row_no,
                    item_no,
                    breakdown,
                    is_total,
                    account_groups,
                    label,
                    column_no,
                    kind,
                    fiscal_year,
                    amount_eur,
                    check_status,
                    document_sha256,
                    page,
                    supplement,
                    supplement_document_sha256,
                    supplement_page,
                    item_kind,
                    account,
                    product,
                    source_line,
                    supplement_source_line
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                dropped_rows,
            )
        if evaluated.supplement_overall_cells:
            overall_rows = [
                (
                    release_id,
                    ars,
                    loaded.plan_year,
                    o.statement,
                    o.supplement,
                    o.row_no,
                    o.column_no,
                    o.kind,
                    o.fiscal_year,
                    o.amount_eur,
                    o.document_sha256,
                    o.page,
                    o.source_line,
                )
                for o in sorted(
                    evaluated.supplement_overall_cells,
                    key=lambda x: (x.statement, x.supplement, x.row_no, x.column_no),
                )
            ]
            cur.executemany(
                """
                INSERT INTO published.haushalt_supplement_overall (
                    release_id,
                    ars,
                    plan_year,
                    statement,
                    supplement,
                    row_no,
                    column_no,
                    kind,
                    fiscal_year,
                    amount_eur,
                    document_sha256,
                    page,
                    source_line
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s
                )
                """,
                overall_rows,
            )
    elif evaluated.candidate_table_ids:
        plain_table_ids = [
            tid for tid in evaluated.candidate_table_ids if tid not in evaluated.table_overrides
        ]
        if plain_table_ids:
            cur.execute(
                """
                INSERT INTO published.haushalt_amount (
                    release_id,
                    ars,
                    plan_year,
                    statement,
                    unit_slug,
                    part,
                    position,
                    row_no,
                    item_no,
                    breakdown,
                    is_total,
                    account_groups,
                    label,
                    column_no,
                    kind,
                    fiscal_year,
                    amount_eur,
                    check_status,
                    document_sha256,
                    page,
                    item_kind,
                    account,
                    product,
                    source_line
                )
                SELECT
                    %s,
                    %s,
                    %s,
                    pt.statement,
                    u.slug,
                    pt.part,
                    l.position,
                    l.row_no,
                    l.item_no,
                    l.breakdown,
                    l.is_total,
                    l.account_groups,
                    l.label,
                    a.column_no,
                    a.kind,
                    a.fiscal_year,
                    a.amount_eur,
                    pt.check_status,
                    %s,
                    l.page,
                    l.item_kind,
                    l.account,
                    l.product,
                    l.source_line
                FROM haushalt.plan_table pt
                JOIN haushalt.unit u ON u.id = pt.unit_id
                JOIN haushalt.line l ON l.table_id = pt.id
                JOIN haushalt.amount a ON a.line_id = l.id
                WHERE pt.id = ANY(%s)
                ORDER BY pt.statement, u.slug, pt.part, l.position, a.column_no
                """,
                (
                    release_id,
                    ars,
                    loaded.plan_year,
                    loaded.sha256,
                    plain_table_ids,
                ),
            )
        for tid in evaluated.candidate_table_ids:
            override = evaluated.table_overrides.get(tid)
            if override is None:
                continue
            if override.amended_lines is not None:
                amended_amount_rows = [
                    (
                        release_id,
                        ars,
                        loaded.plan_year,
                        override.statement,
                        override.unit_slug,
                        override.part,
                        line.position,
                        line.row_no,
                        line.item_no,
                        line.breakdown,
                        line.is_total,
                        list(line.account_groups),
                        line.label,
                        amt.column_no,
                        amt.kind,
                        amt.fiscal_year,
                        amt.amount_eur,
                        override.check_status,
                        loaded.sha256,
                        line.page,
                        None,
                        None,
                        None,
                        None,
                        None,
                        *_resolve_item_fields(
                            line.item_no,
                            line.item_kind,
                            line.account,
                            line.product,
                            profile=instance.profile,
                        ),
                        line.source_line,
                        None,
                    )
                    for line in sorted(override.amended_lines, key=lambda ln: ln.position)
                    for amt in sorted(line.amounts, key=lambda a: a.column_no)
                ]
                if amended_amount_rows:
                    cur.executemany(
                        """
                        INSERT INTO published.haushalt_amount (
                            release_id,
                            ars,
                            plan_year,
                            statement,
                            unit_slug,
                            part,
                            position,
                            row_no,
                            item_no,
                            breakdown,
                            is_total,
                            account_groups,
                            label,
                            column_no,
                            kind,
                            fiscal_year,
                            amount_eur,
                            check_status,
                            document_sha256,
                            page,
                            supplement,
                            replaced_amount_eur,
                            replaced_document_sha256,
                            replaced_page,
                            supplement_derived,
                            item_kind,
                            account,
                            product,
                            source_line,
                            replaced_source_line
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        """,
                        amended_amount_rows,
                    )
                continue
            cur.execute(
                """
                INSERT INTO published.haushalt_amount (
                    release_id,
                    ars,
                    plan_year,
                    statement,
                    unit_slug,
                    part,
                    position,
                    row_no,
                    item_no,
                    breakdown,
                    is_total,
                    account_groups,
                    label,
                    column_no,
                    kind,
                    fiscal_year,
                    amount_eur,
                    check_status,
                    document_sha256,
                    page,
                    item_kind,
                    account,
                    product,
                    source_line
                )
                SELECT
                    %s,
                    %s,
                    %s,
                    pt.statement,
                    %s,
                    %s,
                    l.position,
                    l.row_no,
                    l.item_no,
                    l.breakdown,
                    l.is_total,
                    l.account_groups,
                    l.label,
                    a.column_no,
                    a.kind,
                    a.fiscal_year,
                    a.amount_eur,
                    %s,
                    %s,
                    l.page,
                    l.item_kind,
                    l.account,
                    l.product,
                    l.source_line
                FROM haushalt.plan_table pt
                JOIN haushalt.line l ON l.table_id = pt.id
                JOIN haushalt.amount a ON a.line_id = l.id
                WHERE pt.id = %s
                ORDER BY l.position, a.column_no
                """,
                (
                    release_id,
                    ars,
                    loaded.plan_year,
                    override.unit_slug,
                    override.part,
                    override.check_status,
                    loaded.sha256,
                    tid,
                ),
            )


def _insert_accounts_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: AccountsReleaseChecks,
) -> None:
    rows: list[tuple[Any, ...]] = [
        (
            release_id,
            chk.fiscal_year,
            "previous_year",
            chk.prior_year,
            chk.prior_sha256,
            chk.income_diff_cents,
            chk.expenses_diff_cents,
            chk.result_diff_cents,
            "cents",
        )
        for chk in checks.previous_year
    ]
    rows.extend(
        (
            release_id,
            chk.fiscal_year,
            "plan_comparison",
            chk.plan_year,
            chk.plan_sha256,
            chk.income_diff_eur,
            chk.expenses_diff_eur,
            chk.result_diff_eur,
            "eur",
        )
        for chk in checks.plan_comparisons
    )
    if not rows:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_accounts_check (
            release_id, fiscal_year, check_kind, other_year, other_sha256,
            income_diff, expenses_diff, result_diff, unit
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        rows,
    )


def _correction_rows_from_summary(
    summary: PlanReleaseSummary,
    *,
    whole_budget_levels: frozenset[str],
) -> list[CorrectionRow]:
    """Build ordered ``CorrectionRow`` snapshot entries for one evaluated plan summary."""
    corr_list: list[CorrectionRow] = []
    for ref in sorted(
        summary.refiled_tables,
        key=lambda r: (r.page or 0, r.source_line or 0, r.statement, r.to_unit_slug, r.part),
    ):
        corr_list.append(
            CorrectionRow(
                kind="refile",
                unit_slug=ref.to_unit_slug,
                unit_level=ref.to_level,
                unit_key=ref.to_key,
                unit_name=ref.to_unit_name,
                statement=ref.statement,
                part=ref.part,
                page=ref.page,
                printed_level=ref.from_level,
                printed_key=ref.from_key,
                printed_name=ref.from_unit_name,
                row_no=None,
                item_no=None,
                label=None,
                column_no=None,
                fiscal_year=None,
                column_kind=None,
                printed_eur=None,
                corrected_eur=None,
                note=ref.note,
                note_en=ref.note_en,
                unit_is_whole_budget=ref.to_level in whole_budget_levels,
                printed_code=ref.from_code,
                printed_unit_slug=ref.from_unit_slug,
                group_id=ref.group_id,
                group_title=ref.group_title,
                group_title_en=ref.group_title_en,
                group_reason=ref.group_reason,
                group_reason_en=ref.group_reason_en,
                source_line=ref.source_line,
            )
        )
    for am in sorted(
        summary.amended_cells,
        key=lambda a: (
            a.page or 0,
            a.source_line or 0,
            a.statement,
            a.unit_slug,
            a.part,
            a.row,
            a.item or "",
            a.column,
        ),
    ):
        corr_list.append(
            CorrectionRow(
                kind="amend",
                unit_slug=am.unit_slug,
                unit_level=am.unit_level,
                unit_key=am.unit_key,
                unit_name=am.unit_name,
                statement=am.statement,
                part=am.part,
                page=am.page,
                printed_level=None,
                printed_key=None,
                printed_name=None,
                row_no=am.row,
                item_no=am.item,
                label=am.label,
                column_no=am.column,
                fiscal_year=am.fiscal_year,
                column_kind=am.column_kind,
                printed_eur=am.printed,
                corrected_eur=am.corrected,
                note=am.note,
                note_en=am.note_en,
                unit_is_whole_budget=am.unit_level in whole_budget_levels,
                printed_code=None,
                printed_unit_slug=None,
                group_id=am.group_id,
                group_title=am.group_title,
                group_title_en=am.group_title_en,
                group_reason=am.group_reason,
                group_reason_en=am.group_reason_en,
                source_line=am.source_line,
            )
        )
    for zt in sorted(
        summary.zeroed_tables,
        key=lambda z: (z.unit_slug, z.statement, z.part),
    ):
        corr_list.append(
            CorrectionRow(
                kind="zero_table",
                unit_slug=zt.unit_slug,
                unit_level=zt.unit_level,
                unit_key=zt.unit_key,
                unit_name=zt.unit_name,
                statement=zt.statement,
                part=zt.part,
                page=zt.pages[0],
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
                note=zt.note,
                note_en=zt.note_en,
                unit_is_whole_budget=zt.unit_level in whole_budget_levels,
                printed_code=None,
                printed_unit_slug=None,
                group_id=zt.group_id,
                group_title=zt.group_title,
                group_title_en=zt.group_title_en,
                group_reason=zt.group_reason,
                group_reason_en=zt.group_reason_en,
                printed_pages=zt.pages,
                evidence_pages=zt.evidence_pages,
                printed_source=zt.printed_source,
                printed_totals=zt.printed_totals,
            )
        )
    return corr_list


def _build_snapshot_for_income_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    label: str,
    released_at: datetime,
    licence: str,
    ars: str,
    area_name: str,
    note: str | None,
    amounts_rows: Sequence[Sequence[Any]],
    units_rows: Sequence[Sequence[Any]],
    documents_rows: Sequence[Sequence[Any]],
    tax_rows: Sequence[Any],
    tax_corrections: Sequence[Any],
    profile: StateProfile,
    held_back_by_doc: Mapping[tuple[int, str], Sequence[HeldBackRow]] | None = None,
    corrections_by_doc: Mapping[tuple[int, str], Sequence[CorrectionRow]] | None = None,
) -> PublishedRelease | None:
    if not documents_rows or not amounts_rows:
        return None
    from malenter.freeze import ReleaseRow

    held_map: Mapping[tuple[int, str], Sequence[HeldBackRow]] = held_back_by_doc or {}
    corr_map: Mapping[tuple[int, str], Sequence[CorrectionRow]] = corrections_by_doc or {}

    has_supplements = any(len(r) > 9 and r[9] is not None for r in documents_rows)
    dropped_rows_raw = (
        cur.execute(
            """
            SELECT ars, plan_year, statement, unit_slug, part, position, row_no,
                   item_no, breakdown, is_total, account_groups, label, column_no,
                   kind, fiscal_year, amount_eur, check_status, document_sha256, page,
                   supplement, supplement_document_sha256, supplement_page,
                   item_kind, account, product, source_line, supplement_source_line
            FROM published.haushalt_dropped_item
            WHERE release_id = %s
            ORDER BY plan_year, statement, unit_slug, part, position, column_no
            """,
            (release_id,),
        ).fetchall()
        if has_supplements
        else []
    )
    supp_overall_raw = (
        cur.execute(
            """
            SELECT ars, plan_year, statement, supplement, row_no, column_no, kind,
                   fiscal_year, amount_eur, document_sha256, page, source_line
            FROM published.haushalt_supplement_overall
            WHERE release_id = %s
            ORDER BY plan_year, statement, supplement, row_no, column_no
            """,
            (release_id,),
        ).fetchall()
        if has_supplements
        else []
    )

    release_row = ReleaseRow(
        release_id=release_id,
        dataset_id=DATASET_ID,
        label=label,
        released_at=released_at,
        licence=licence,
        ars=ars,
        area_name=area_name,
        note=note,
    )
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
            held_back_tables=tuple(held_map.get((int(r[0]), str(r[4]).strip()), ())),
            corrections=tuple(corr_map.get((int(r[0]), str(r[4]).strip()), ())),
            supplement=None if len(r) <= 9 or r[9] is None else int(r[9]),
            source_date=None if len(r) <= 10 else r[10],
            tax_overview_unreadable=_parse_json_page_list(r[11]) if len(r) > 11 else (),
            schedules_unreadable=_parse_json_page_list(r[15]) if len(r) > 15 else (),
            skipped_pages=_parse_json_page_list(r[12]) if len(r) > 12 else (),
            outlined_pages=_parse_int_list(r[13]) if len(r) > 13 else (),
            source_lines=None if len(r) <= 14 or r[14] is None else int(r[14]),
        )
        for r in documents_rows
    )
    units = tuple(
        UnitRow(
            plan_year=int(r[0]),
            slug=str(r[1]),
            level=str(r[2]),
            key=None if r[3] is None else str(r[3]),
            code=None if r[4] is None else str(r[4]),
            name=str(r[5]),
            parent_slug=None if r[6] is None else str(r[6]),
            is_whole_budget=bool(r[7]) if len(r) > 7 else False,
            moved_to_year=None if len(r) <= 8 or r[8] is None else int(r[8]),
            moved_to_key=None if len(r) <= 9 or r[9] is None else str(r[9]),
            building_for_slug=None if len(r) <= 10 or r[10] is None else str(r[10]),
        )
        for r in units_rows
    )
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
            account_groups=tuple(str(g) for g in (r[10] or ())),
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
        for r in amounts_rows
    )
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
            account_groups=tuple(str(g) for g in (r[10] or ())),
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
        for r in dropped_rows_raw
        if len(r) >= 22
    )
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
        for r in supp_overall_raw
        if len(r) >= 11
    )
    tax_overview = tuple(
        TaxOverviewRow(
            ars=r.ars,
            line_code=r.line_code,
            section=r.section,
            is_total=r.is_total,
            label=r.label,
            fiscal_year=r.fiscal_year,
            kind=r.kind,
            amount_eur=r.amount_eur,
            precision_eur=r.precision_eur,
            source_kind=r.source_kind,
            source_plan_year=r.source_plan_year,
            source_supplement=r.source_supplement,
            document_sha256=r.document_sha256,
            page=r.page,
            selected=r.selected,
            footnote=r.footnote,
            calculated_sources=r.calculated_sources,
        )
        for r in tax_rows
    )
    tax_overview_corrections = tuple(
        TaxOverviewCorrectionRow(
            ars=ars,
            position=pos,
            kind=c.kind,
            fiscal_year=c.fiscal_year,
            source_plan_year=c.source_plan_year,
            source_supplement=c.source_supplement,
            document_sha256=c.document_sha256,
            page=c.page,
            printed_head=c.printed_head,
            resolved_kind=c.resolved_kind,
            line_code=c.line_code,
            printed_eur=c.printed_eur,
            accounts_eur=c.accounts_eur,
            note=c.note,
            note_en=c.note_en,
        )
        for pos, c in enumerate(tax_corrections, 1)
    )
    return PublishedRelease(
        release=release_row,
        documents=documents,
        units=units,
        amounts=amounts,
        profile=profile,
        dropped_items=dropped_items,
        supplement_overall=supplement_overall,
        tax_overview=tax_overview,
        tax_overview_corrections=tax_overview_corrections,
    )


def _insert_income_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[IncomeCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_income_check (
            release_id, ars, fiscal_year, view_basis, section, slug_en,
            status, accounts_sum_eur, printed_row_eur, gap_eur, unreported_count
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        [
            (
                release_id,
                chk.ars,
                chk.fiscal_year,
                chk.view_basis,
                chk.section,
                chk.slug_en,
                chk.status,
                chk.accounts_sum_eur,
                chk.printed_row_eur,
                chk.gap_eur,
                chk.unreported_count,
            )
            for chk in checks
        ],
    )


def _fetch_load_tax_overviews(
    cur: psycopg.Cursor[Any],
    load_sources: Sequence[tuple[int, str, int, int | None, str, str]],
) -> list[LoadedTaxOverviewTable]:
    """Load tax-overview tables and cell amounts for the given passing loads."""
    if not load_sources:
        return []
    load_ids = [item[0] for item in load_sources]
    meta_by_load = {item[0]: item[1:] for item in load_sources}
    table_rows = cur.execute(
        """
        SELECT id, load_id, page, unit_eur, check_status, check_notes, footnotes
        FROM haushalt.tax_overview_table
        WHERE load_id = ANY(%s)
        ORDER BY load_id ASC, page ASC
        """,
        (load_ids,),
    ).fetchall()
    if not table_rows:
        return []
    table_ids = [int(r[0]) for r in table_rows]
    amount_rows = cur.execute(
        """
        SELECT
            table_id, position, line_code, section, is_total, label,
            column_pos, fiscal_year, printed_kind, raw_kind, footnote_marks, amount_eur
        FROM haushalt.tax_overview_amount
        WHERE table_id = ANY(%s)
        ORDER BY table_id ASC, position ASC, column_pos ASC
        """,
        (table_ids,),
    ).fetchall()
    amounts_by_table: dict[int, list[LoadedTaxOverviewAmount]] = {}
    for ar in amount_rows:
        amounts_by_table.setdefault(int(ar[0]), []).append(
            LoadedTaxOverviewAmount(
                position=int(ar[1]),
                line_code=str(ar[2]),
                section=str(ar[3]),
                is_total=bool(ar[4]),
                label=str(ar[5]),
                column_pos=int(ar[6]),
                fiscal_year=int(ar[7]),
                printed_kind=None if ar[8] is None else str(ar[8]),
                raw_kind=None if ar[9] is None else str(ar[9]),
                footnote_marks=tuple(str(m) for m in (ar[10] or ())),
                amount_eur=int(ar[11]),
            )
        )
    result: list[LoadedTaxOverviewTable] = []
    for tr in table_rows:
        tid = int(tr[0])
        lid = int(tr[1])
        source_kind, source_plan_year, source_supplement, sha256, title = meta_by_load[lid]
        raw_fn = tr[6]
        footnotes = json.loads(raw_fn) if isinstance(raw_fn, str) and raw_fn.strip() else {}
        result.append(
            LoadedTaxOverviewTable(
                source_kind=source_kind,
                source_plan_year=source_plan_year,
                source_supplement=source_supplement,
                document_sha256=sha256,
                document_title=title,
                page=int(tr[2]),
                unit_eur=int(tr[3]),
                check_status=str(tr[4]),
                check_notes=None if tr[5] is None else str(tr[5]),
                footnotes=footnotes,
                amounts=tuple(amounts_by_table.get(tid, ())),
            )
        )
    return result


def _insert_flow_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[FlowCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_flow_check (
            release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
            column_role, status, root_income_eur, income_sum_eur, income_gap_eur,
            income_tolerance_eur, root_expenses_eur, expenses_sum_eur, expenses_gap_eur,
            expenses_tolerance_eur
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        [
            (
                release_id,
                c.ars,
                c.fiscal_year,
                c.view_basis,
                c.source_kind,
                c.source_plan_year,
                c.column_role,
                c.status,
                c.root_income_eur,
                c.income_sum_eur,
                c.income_gap_eur,
                c.income_tolerance_eur,
                c.root_expenses_eur,
                c.expenses_sum_eur,
                c.expenses_gap_eur,
                c.expenses_tolerance_eur,
            )
            for c in checks
        ],
    )


def _insert_investment_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[InvestmentCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_investment_check (
            release_id, ars, fiscal_year, view_basis, source_kind, source_plan_year,
            column_role, is_accounts_fallback, status, units_sum_eur, root_total_eur,
            undistributed_eur, gap_eur, unit_count, whole_budget_diffs
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        [
            (
                release_id,
                c.ars,
                c.fiscal_year,
                c.view_basis,
                c.source_kind,
                c.source_plan_year,
                c.column_role,
                c.is_accounts_fallback,
                c.status,
                c.units_sum_eur,
                c.root_total_eur,
                c.undistributed_eur,
                c.gap_eur,
                c.unit_count,
                json.dumps(list(c.whole_budget_diffs), ensure_ascii=False),
            )
            for c in checks
        ],
    )


def _insert_result_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[ResultCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_result_check (
            release_id, ars, fiscal_year, view_basis, source_plan_year,
            column_role, whole_budget_diffs
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        [
            (
                release_id,
                c.ars,
                c.fiscal_year,
                c.view_basis,
                c.source_plan_year,
                c.column_role,
                json.dumps(list(c.whole_budget_diffs), ensure_ascii=False),
            )
            for c in checks
        ],
    )


def _insert_supplement_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[SupplementCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_supplement_check (
            release_id, ars, plan_year, supplement_count, status,
            result_overall_status, financial_overall_status, commitment_status,
            changed_units_count, derived_units_count, changed_tables_count,
            dropped_items_count, tax_overview_changed_count, tax_overview_unchanged_count,
            tax_overview_verdicts
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        [
            (
                release_id,
                c.ars,
                c.plan_year,
                c.supplement_count,
                c.status,
                c.result_overall_status,
                c.financial_overall_status,
                c.commitment_status,
                c.changed_units_count,
                c.derived_units_count,
                c.changed_tables_count,
                c.dropped_items_count,
                c.tax_overview_changed_count,
                c.tax_overview_unchanged_count,
                json.dumps(list(c.tax_overview_verdicts), ensure_ascii=False),
            )
            for c in checks
        ],
    )


def _insert_caveat_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[CaveatCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_caveat_check (
            release_id, ars, sha256, doc_kind, plan_year, status,
            total_corrections_count, group_count,
            root_result_affected_count, root_result_short_changed_count,
            root_financial_affected_count, root_financial_short_changed_count,
            unused_row_corrections_count,
            held_back_result_count, held_back_financial_count,
            confirmed_complete_columns
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        """,
        [
            (
                release_id,
                c.ars,
                c.sha256,
                c.doc_kind,
                c.plan_year,
                c.status,
                c.total_corrections_count,
                c.group_count,
                c.root_result_affected_count,
                c.root_result_short_changed_count,
                c.root_financial_affected_count,
                c.root_financial_short_changed_count,
                c.unused_row_corrections_count,
                c.held_back_result_count,
                c.held_back_financial_count,
                json.dumps(list(c.confirmed_complete_columns), ensure_ascii=False),
            )
            for c in checks
        ],
    )


def _insert_lens_unit_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    checks: Sequence[LensUnitCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_lens_unit_check (
            release_id, ars, plan_year, view, status, shared_unit_count, financial_unit_count
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        [
            (
                release_id,
                c.ars,
                c.plan_year,
                c.view,
                c.status,
                c.shared_unit_count,
                c.financial_unit_count,
            )
            for c in checks
        ],
    )


def _insert_cash_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    checks: Sequence[CashCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_cash_check (
            release_id, ars, sha256, doc_kind, plan_year, status,
            rolls_forward, opening_unpopulated, columns, breaks
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb)
        """,
        [
            (
                release_id,
                ars,
                c.sha256,
                c.doc_kind,
                c.plan_year,
                c.status,
                c.rolls_forward,
                c.opening_unpopulated,
                json.dumps(list(c.columns), ensure_ascii=False),
                json.dumps(list(c.breaks), ensure_ascii=False),
            )
            for c in checks
        ],
    )


def _fetch_loaded_schedules(
    cur: psycopg.Cursor[Any],
    load_meta: Sequence[tuple[int, str, int, int | None, str]],
) -> list[LoadedScheduleTable]:
    """Read loaded internal schedule tables for ``(load_id, source_kind, plan_year, supplement, sha256)``."""
    from decimal import Decimal as _Decimal

    result: list[LoadedScheduleTable] = []
    for load_id, source_kind, plan_year, supplement, sha256 in load_meta:
        tbl_rows = cur.execute(
            """
            SELECT id, schedule, legal_reference, title, pages, source_lines,
                   unit_eur, is_empty_notice, empty_notice_text,
                   check_status, check_notes, footnotes
            FROM haushalt.schedule_table
            WHERE load_id = %s
            ORDER BY id ASC
            """,
            (load_id,),
        ).fetchall()
        for tr in tbl_rows:
            table_id = int(tr[0])
            raw_fn = tr[11]
            fn_map = (
                json.loads(raw_fn)
                if isinstance(raw_fn, str)
                else (dict(raw_fn) if isinstance(raw_fn, Mapping) else {})
            )
            r_rows = cur.execute(
                """
                SELECT id, position, row_key, printed_label, section, is_total, page, source_line
                FROM haushalt.schedule_row
                WHERE schedule_table_id = %s
                ORDER BY position ASC
                """,
                (table_id,),
            ).fetchall()
            loaded_rows: list[LoadedScheduleRow] = []
            for rr in r_rows:
                row_id = int(rr[0])
                a_rows = cur.execute(
                    """
                    SELECT column_meaning, basis, basis_inferred, fiscal_year, as_of_date,
                           maturity_year, maturity_open_ended, amount, unit, precision_eur,
                           footnote_marks, page, source_line
                    FROM haushalt.schedule_amount
                    WHERE schedule_row_id = %s
                    ORDER BY id ASC
                    """,
                    (row_id,),
                ).fetchall()
                loaded_amounts = tuple(
                    LoadedScheduleAmount(
                        column_meaning=str(ar[0]),
                        basis=None if ar[1] is None else str(ar[1]),
                        basis_inferred=bool(ar[2]),
                        fiscal_year=None if ar[3] is None else int(ar[3]),
                        as_of_date=ar[4],
                        maturity_year=None if ar[5] is None else int(ar[5]),
                        maturity_open_ended=bool(ar[6]),
                        amount=_Decimal(ar[7]),
                        unit=str(ar[8]),
                        precision_eur=None if ar[9] is None else int(ar[9]),
                        footnote_marks=tuple(str(m) for m in (ar[10] or ())),
                        page=None if ar[11] is None else int(ar[11]),
                        source_line=None if ar[12] is None else int(ar[12]),
                    )
                    for ar in a_rows
                )
                loaded_rows.append(
                    LoadedScheduleRow(
                        position=int(rr[1]),
                        row_key=str(rr[2]),
                        printed_label=None if rr[3] is None else str(rr[3]),
                        section=None if rr[4] is None else str(rr[4]),
                        is_total=bool(rr[5]),
                        page=None if rr[6] is None else int(rr[6]),
                        source_line=None if rr[7] is None else int(rr[7]),
                        amounts=loaded_amounts,
                    )
                )
            c_rows = cur.execute(
                """
                SELECT check_kind, subject, fiscal_year, printed_value, computed_value,
                       tolerance, status, page, source_line, note
                FROM haushalt.schedule_sum_check
                WHERE schedule_table_id = %s
                ORDER BY id ASC
                """,
                (table_id,),
            ).fetchall()
            loaded_checks = tuple(
                LoadedScheduleCheck(
                    check_kind=str(cr[0]),
                    subject=str(cr[1]),
                    fiscal_year=None if cr[2] is None else int(cr[2]),
                    printed_value=_Decimal(cr[3]),
                    computed_value=_Decimal(cr[4]),
                    tolerance=_Decimal(cr[5]),
                    status=str(cr[6]),
                    page=None if cr[7] is None else int(cr[7]),
                    source_line=None if cr[8] is None else int(cr[8]),
                    note=None if cr[9] is None else str(cr[9]),
                )
                for cr in c_rows
            )
            result.append(
                LoadedScheduleTable(
                    schedule=str(tr[1]),
                    legal_reference=str(tr[2]),
                    title=str(tr[3]),
                    source_kind=source_kind,
                    source_plan_year=plan_year,
                    source_supplement=supplement,
                    document_sha256=sha256,
                    pages=tuple(int(p) for p in (tr[4] or ())),
                    source_lines=tuple(int(ln) for ln in (tr[5] or ())),
                    unit_eur=None if tr[6] is None else int(tr[6]),
                    is_empty_notice=bool(tr[7]),
                    empty_notice_text=None if tr[8] is None else str(tr[8]),
                    check_status=str(tr[9]),
                    check_notes=None if tr[10] is None else str(tr[10]),
                    footnotes=fn_map,
                    rows=tuple(loaded_rows),
                    sum_checks=loaded_checks,
                )
            )
    return result


def _insert_published_schedules(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    reconciled: ReconciledSchedules,
) -> None:
    if reconciled.tables:
        cur.executemany(
            """
            INSERT INTO published.haushalt_schedule (
                release_id, ars, position, schedule, legal_reference, title,
                source_kind, source_plan_year, source_supplement, document_sha256,
                pages, source_lines, unit_eur, is_empty_notice, empty_notice_text,
                check_status, check_notes, footnotes
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s::jsonb
            )
            """,
            [
                (
                    release_id,
                    ars,
                    t.position,
                    t.schedule,
                    t.legal_reference,
                    t.title,
                    t.source_kind,
                    t.source_plan_year,
                    t.source_supplement,
                    t.document_sha256,
                    list(t.pages),
                    list(t.source_lines),
                    t.unit_eur,
                    t.is_empty_notice,
                    t.empty_notice_text,
                    t.check_status,
                    t.check_notes,
                    json.dumps(dict(t.footnotes), sort_keys=True, ensure_ascii=False)
                    if t.footnotes
                    else None,
                )
                for t in reconciled.tables
            ],
        )
    if reconciled.rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_schedule_row (
                release_id, ars, position, schedule, source_kind, source_plan_year,
                source_supplement, document_sha256, row_order, row_key,
                printed_label, section, is_total, page, source_line
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    ars,
                    r.position,
                    r.schedule,
                    r.source_kind,
                    r.source_plan_year,
                    r.source_supplement,
                    r.document_sha256,
                    r.row_order,
                    r.row_key,
                    r.printed_label,
                    r.section,
                    r.is_total,
                    r.page,
                    r.source_line,
                )
                for r in reconciled.rows
            ],
        )
    if reconciled.amounts:
        cur.executemany(
            """
            INSERT INTO published.haushalt_schedule_amount (
                release_id, ars, position, schedule, row_key, printed_label,
                section, is_total, column_meaning, basis, basis_inferred,
                fiscal_year, as_of_date, maturity_year, maturity_open_ended,
                amount, unit, precision_eur, source_kind, source_plan_year,
                source_supplement, document_sha256, page, source_line,
                selected, footnote
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                (
                    release_id,
                    ars,
                    a.position,
                    a.schedule,
                    a.row_key,
                    a.printed_label,
                    a.section,
                    a.is_total,
                    a.column_meaning,
                    a.basis,
                    a.basis_inferred,
                    a.fiscal_year,
                    a.as_of_date,
                    a.maturity_year,
                    a.maturity_open_ended,
                    a.amount,
                    a.unit,
                    a.precision_eur,
                    a.source_kind,
                    a.source_plan_year,
                    a.source_supplement,
                    a.document_sha256,
                    a.page,
                    a.source_line,
                    a.selected,
                    a.footnote,
                )
                for a in reconciled.amounts
            ],
        )
    if reconciled.checks:
        cur.executemany(
            """
            INSERT INTO published.haushalt_schedule_check (
                release_id, ars, position, schedule, check_kind, subject,
                fiscal_year, as_of_date, status, expected_amount, observed_amount,
                diff_amount, tolerance, unit, source_kind, source_plan_year,
                source_supplement, document_sha256, page, source_line,
                other_schedule, other_document_sha256, other_page,
                observed_basis, expected_basis, note, note_en
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            [
                (
                    release_id,
                    ars,
                    c.position,
                    c.schedule,
                    c.check_kind,
                    c.subject,
                    c.fiscal_year,
                    c.as_of_date,
                    c.status,
                    c.expected_amount,
                    c.observed_amount,
                    c.diff_amount,
                    c.tolerance,
                    c.unit,
                    c.source_kind,
                    c.source_plan_year,
                    c.source_supplement,
                    c.document_sha256,
                    c.page,
                    c.source_line,
                    c.other_schedule,
                    c.other_document_sha256,
                    c.other_page,
                    c.observed_basis,
                    c.expected_basis,
                    c.note,
                    c.note_en,
                )
                for c in reconciled.checks
            ],
        )


def _extract_financial_statement_debt_flows(
    snapshot: Any,
    profile: StateProfile,
) -> tuple[
    dict[tuple[int, str], tuple[Any, str, int | None]],
    dict[tuple[int, str], tuple[Any, str, int | None]],
]:
    """Extract borrowing & redemption amounts from released overall financial statements.

    Includes annual accounts, applied supplementary overall financial plans
    (``published.haushalt_supplement_overall``), budget-year plans, and
    multi-year financial-planning columns (``fiscal_year >= plan_year``).
    """
    from decimal import Decimal as _Decimal

    borrowing: dict[tuple[int, str], tuple[Any, str, int | None]] = {}
    redemption: dict[tuple[int, str], tuple[Any, str, int | None]] = {}
    borr_rank: dict[tuple[int, str], tuple[int, int, int]] = {}
    red_rank: dict[tuple[int, str], tuple[int, int, int]] = {}
    if snapshot is None:
        return borrowing, redemption

    borr_row = profile.overall_financial.financing_in_rows[0]
    red_row = profile.overall_financial.financing_out_rows[0]
    whole_slugs = {
        (u.plan_year, u.slug)
        for u in snapshot.units
        if u.is_whole_budget or u.slug == ACCOUNTS_UNIT_SLUG
    }
    doc_kind_by_sha = {d.sha256: d.kind for d in snapshot.documents}
    for amt in snapshot.amounts:
        if amt.statement != "financial" or amt.item_no is not None:
            continue
        if (amt.plan_year, amt.unit_slug) not in whole_slugs:
            continue
        if amt.fiscal_year is None or amt.row_no not in {borr_row, red_row}:
            continue
        dk = doc_kind_by_sha.get(amt.document_sha256, "budget_plan")
        if dk == "annual_accounts" and amt.kind == "result" and amt.fiscal_year == amt.plan_year:
            fs_kind = "actual"
            rank = (3, amt.plan_year, 0)
        elif dk != "annual_accounts" and amt.kind == "plan" and amt.fiscal_year >= amt.plan_year:
            fs_kind = "plan"
            rank = (
                1 if amt.fiscal_year == amt.plan_year else 0,
                amt.plan_year,
                amt.supplement or 0,
            )
        else:
            continue
        val = abs(_Decimal(amt.amount_eur))
        key = (amt.fiscal_year, fs_kind)
        if amt.row_no == borr_row and (key not in borr_rank or rank >= borr_rank[key]):
            borr_rank[key] = rank
            borrowing[key] = (val, amt.document_sha256, amt.page)
        elif amt.row_no == red_row and (key not in red_rank or rank >= red_rank[key]):
            red_rank[key] = rank
            redemption[key] = (val, amt.document_sha256, amt.page)

    for ov in getattr(snapshot, "supplement_overall", ()) or ():
        if (
            ov.statement != "financial"
            or ov.kind != "plan"
            or ov.fiscal_year is None
            or ov.fiscal_year < ov.plan_year
            or ov.row_no not in {borr_row, red_row}
        ):
            continue
        val = abs(_Decimal(ov.amount_eur))
        key = (ov.fiscal_year, "plan")
        rank = (2 if ov.fiscal_year == ov.plan_year else 0, ov.plan_year, int(ov.supplement))
        if ov.row_no == borr_row and (key not in borr_rank or rank >= borr_rank[key]):
            borr_rank[key] = rank
            borrowing[key] = (val, ov.document_sha256, ov.page)
        elif ov.row_no == red_row and (key not in red_rank or rank >= red_rank[key]):
            red_rank[key] = rank
            redemption[key] = (val, ov.document_sha256, ov.page)
    return borrowing, redemption


def _extract_financial_statement_debt_flows_by_plan(
    snapshot: Any,
    profile: StateProfile,
) -> tuple[
    dict[tuple[int, int, int, str], tuple[Any, str, int | None]],
    dict[tuple[int, int, int, str], tuple[Any, str, int | None]],
]:
    """Extract per-document overall financial-statement flows keyed by ``(plan_year, supplement_no, fiscal_year, kind)``.

    ``supplement_no`` is ``0`` for original budget plans and annual accounts, and the
    1-based supplement number for supplementary budgets (read from
    ``published.haushalt_supplement_overall`` and preserved ``replaced_amount_eur``
    so original plan and supplement each compare against their own financial plan).
    """
    from decimal import Decimal as _Decimal

    borrowing: dict[tuple[int, int, int, str], tuple[Any, str, int | None]] = {}
    redemption: dict[tuple[int, int, int, str], tuple[Any, str, int | None]] = {}
    if snapshot is None:
        return borrowing, redemption

    borr_row = profile.overall_financial.financing_in_rows[0]
    red_row = profile.overall_financial.financing_out_rows[0]
    whole_slugs = {
        (u.plan_year, u.slug)
        for u in snapshot.units
        if u.is_whole_budget or u.slug == ACCOUNTS_UNIT_SLUG
    }
    doc_kind_by_sha = {d.sha256: d.kind for d in snapshot.documents}
    for amt in snapshot.amounts:
        if amt.statement != "financial" or amt.item_no is not None:
            continue
        if (amt.plan_year, amt.unit_slug) not in whole_slugs:
            continue
        if amt.fiscal_year is None or amt.row_no not in {borr_row, red_row}:
            continue
        dk = doc_kind_by_sha.get(amt.document_sha256, "budget_plan")
        target = borrowing if amt.row_no == borr_row else redemption
        if dk == "annual_accounts" and amt.kind == "result" and amt.fiscal_year == amt.plan_year:
            target[(amt.plan_year, 0, amt.fiscal_year, "actual")] = (
                abs(_Decimal(amt.amount_eur)),
                amt.document_sha256,
                amt.page,
            )
        elif dk != "annual_accounts" and amt.kind == "plan" and amt.fiscal_year >= amt.plan_year:
            if amt.supplement is not None:
                if amt.replaced_amount_eur is not None:
                    target[(amt.plan_year, 0, amt.fiscal_year, "plan")] = (
                        abs(_Decimal(amt.replaced_amount_eur)),
                        amt.replaced_document_sha256 or amt.document_sha256,
                        amt.replaced_page,
                    )
                target[(amt.plan_year, int(amt.supplement), amt.fiscal_year, "plan")] = (
                    abs(_Decimal(amt.amount_eur)),
                    amt.document_sha256,
                    amt.page,
                )
            else:
                target[(amt.plan_year, 0, amt.fiscal_year, "plan")] = (
                    abs(_Decimal(amt.amount_eur)),
                    amt.document_sha256,
                    amt.page,
                )

    # Supplement overall financial plans (`published.haushalt_supplement_overall`) are authoritative
    # for every supplementary budget document.
    for ov in getattr(snapshot, "supplement_overall", ()) or ():
        if (
            ov.statement != "financial"
            or ov.kind != "plan"
            or ov.fiscal_year is None
            or ov.fiscal_year < ov.plan_year
            or ov.row_no not in {borr_row, red_row}
        ):
            continue
        target = borrowing if ov.row_no == borr_row else redemption
        target[(ov.plan_year, int(ov.supplement), ov.fiscal_year, "plan")] = (
            abs(_Decimal(ov.amount_eur)),
            ov.document_sha256,
            ov.page,
        )
    return borrowing, redemption


def _insert_accounts_column_checks(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    checks: Sequence[AccountsColumnCheckRow],
) -> None:
    if not checks:
        return
    cur.executemany(
        """
        INSERT INTO published.haushalt_accounts_column_check (
            release_id, ars, fiscal_year, column_no, column_fiscal_year,
            role, cell_count, nonzero_count, filled, reason
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        [
            (
                release_id,
                ars,
                c.fiscal_year,
                c.column_no,
                c.column_fiscal_year,
                c.role,
                c.cell_count,
                c.nonzero_count,
                c.filled,
                c.reason,
            )
            for c in checks
        ],
    )


def _insert_published_topics(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    topics: Sequence[TopicConfig],
    question_slots: Sequence[QuestionSlotConfig] = (),
) -> None:
    cur.execute(
        """
        INSERT INTO published.haushalt_topic_release (release_id, ars, topic_count)
        VALUES (%s, %s, %s)
        """,
        (release_id, ars, len(topics)),
    )
    if topics:
        cur.executemany(
            """
            INSERT INTO published.haushalt_topic (
                release_id, ars, topic_id, position, name_de, name_en,
                description_de, description_en, measure, featured, link_development,
                synonyms_de, synonyms_en, codes, unit_names, items, items_group_rest
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    ars,
                    topic.id,
                    pos,
                    topic.name_de,
                    topic.name_en,
                    topic.description_de,
                    topic.description_en,
                    topic.measure,
                    topic.featured,
                    topic.link_development,
                    list(topic.synonyms_de),
                    list(topic.synonyms_en),
                    list(topic.codes),
                    list(topic.unit_names),
                    list(topic.items),
                    topic.items_group_rest,
                )
                for pos, topic in enumerate(topics)
            ],
        )
    if question_slots:
        cur.executemany(
            """
            INSERT INTO published.haushalt_question_slot (
                release_id, ars, slot, topic_id, codes
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    ars,
                    qs.slot,
                    qs.topic_id,
                    list(qs.codes),
                )
                for qs in question_slots
            ],
        )


def _fetch_accounts_single_accounts(
    cur: psycopg.Cursor[Any],
    accounts_loads: Sequence[tuple[int, int, str]],
) -> dict[int, dict[str, AccountsSingleAccount]]:
    """Load exact-cent actual single-account items from released annual accounts."""
    if not accounts_loads:
        return {}
    load_ids = [item[0] for item in accounts_loads]
    meta_by_load = {item[0]: (item[1], item[2]) for item in accounts_loads}
    rows = cur.execute(
        """
        SELECT pt.load_id, l.item_no, a.amount_cents, a.amount_eur, l.page
        FROM haushalt.plan_table pt
        JOIN haushalt.line l ON l.table_id = pt.id
        JOIN haushalt.amount a ON a.line_id = l.id
        WHERE pt.load_id = ANY(%s)
          AND pt.statement = 'result'
          AND pt.check_status IN ('exact', 'rounding')
          AND l.item_no IS NOT NULL
          AND a.kind = 'result'
          AND a.fiscal_year = (SELECT ld.plan_year FROM haushalt.load ld WHERE ld.id = pt.load_id)
        ORDER BY pt.load_id ASC, pt.part ASC, l.position ASC
        """,
        (load_ids,),
    ).fetchall()
    by_year: dict[int, dict[str, AccountsSingleAccount]] = {}
    for r in rows:
        lid = int(r[0])
        fy, sha256 = meta_by_load[lid]
        item_no = str(r[1]).strip()
        cents = int(r[2]) if r[2] is not None else int(r[3]) * 100
        page = int(r[4])
        by_year.setdefault(fy, {})[item_no] = AccountsSingleAccount(
            fiscal_year=fy,
            item_no=item_no,
            amount_cents=cents,
            document_sha256=sha256,
            page=page,
        )
    return by_year


def _insert_published_tax_overview(
    cur: psycopg.Cursor[Any],
    *,
    release_id: int,
    ars: str,
    rows: Sequence[ReleasedTaxOverviewRow],
    corrections: Sequence[TaxOverviewCorrectionRecord],
) -> None:
    if rows:
        cur.executemany(
            """
            INSERT INTO published.haushalt_tax_overview (
                release_id, ars, position, line_code, section, is_total, label,
                fiscal_year, kind, amount_eur, precision_eur, source_kind,
                source_plan_year, source_supplement, document_sha256, page,
                selected, footnote, calculated_sources, source_line
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    r.ars,
                    pos,
                    r.line_code,
                    r.section,
                    r.is_total,
                    r.label,
                    r.fiscal_year,
                    r.kind,
                    r.amount_eur,
                    r.precision_eur,
                    r.source_kind,
                    r.source_plan_year,
                    r.source_supplement,
                    r.document_sha256,
                    r.page,
                    r.selected,
                    r.footnote,
                    serialize_calculated_sources(r.calculated_sources),
                    None,
                )
                for pos, r in enumerate(rows, 1)
            ],
        )
    if corrections:
        cur.executemany(
            """
            INSERT INTO published.haushalt_tax_overview_correction (
                release_id, ars, position, kind, fiscal_year, source_plan_year,
                source_supplement, document_sha256, page, printed_head,
                resolved_kind, line_code, printed_eur, accounts_eur, note, note_en
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                (
                    release_id,
                    ars,
                    pos,
                    c.kind,
                    c.fiscal_year,
                    c.source_plan_year,
                    c.source_supplement,
                    c.document_sha256,
                    c.page,
                    c.printed_head,
                    c.resolved_kind,
                    c.line_code,
                    c.printed_eur,
                    c.accounts_eur,
                    c.note,
                    c.note_en,
                )
                for pos, c in enumerate(corrections, 1)
            ],
        )


def _fetch_published_export_rows(
    cur: psycopg.Cursor[Any],
    release_id: int,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    amounts = cur.execute(
        """
        SELECT
            ars, plan_year, statement, unit_slug, part, position, row_no,
            item_no, breakdown, is_total, account_groups, label, column_no,
            kind, fiscal_year, amount_eur, check_status, document_sha256, page,
            supplement, replaced_amount_eur, replaced_document_sha256, replaced_page,
            supplement_derived,
            item_kind, account, product, source_line, replaced_source_line
        FROM published.haushalt_amount
        WHERE release_id = %s
        ORDER BY plan_year, statement, unit_slug, part, position, column_no
        """,
        (release_id,),
    ).fetchall()

    units = cur.execute(
        """
        SELECT plan_year, slug, level, key, code, name, parent_slug,
               is_whole_budget, moved_to_year, moved_to_key, building_for_slug
        FROM published.haushalt_unit
        WHERE release_id = %s
        ORDER BY plan_year, slug
        """,
        (release_id,),
    ).fetchall()

    documents = cur.execute(
        """
        SELECT
            plan_year, kind, title, official_url, sha256, pages, fetched_at,
            tables, held_back, supplement, source_date,
            tax_overview_unreadable, skipped_pages, outlined_pages, source_lines,
            schedules_unreadable
        FROM published.haushalt_document
        WHERE release_id = %s
        ORDER BY plan_year, sha256
        """,
        (release_id,),
    ).fetchall()

    return list(amounts), list(units), list(documents)


def release(
    connection: psycopg.Connection[Any],
    instance: InstanceConfig,
    *,
    released_by: str,
    out_dir: Path | None = None,
    note: str | None = None,
    released_at: datetime | None = None,
    corrections: Sequence[Correction] | None = None,
    topics: Sequence[TopicConfig] | None = None,
    spec_tables_dir: Path | None = None,
) -> ReleaseResult:
    """Release checked budget plans into ``published.*`` and optionally write dataset files.

    Runs inside a single database transaction using only the rights of
    ``malenter_release``. For each loaded plan year of ``instance.area.ars``,
    selects the latest current load, filters out ``failed`` / ``incomplete``
    tables and reviewed ``[[hold_back]]`` entries, verifies the unit hierarchy
    totals, and publishes every passing plan under a new ``core.release``.

    Plans whose structure check fails are left out and reported with their
    offending units. When no plan passes, nothing is written to the database
    or to ``out_dir``.

    Args:
        connection: Open ``psycopg`` connection (with ``malenter_release`` rights).
        instance: Validated instance configuration.
        released_by: Name of the person releasing this version (must be non-empty).
        out_dir: Optional output root directory; dataset files go into
            ``<out_dir>/haushalt/<label>/`` when provided.
        note: Optional release note recorded in ``core.release`` and ``published.release``.
        released_at: Optional release timestamp; defaults to current UTC time.
        corrections: Optional reviewed hold-back entries; defaults to reading
            ``<instance.root>/corrections.toml``.

    Returns:
        A :class:`ReleaseResult` detailing the release and per-plan outcomes.

    Raises:
        CorrectionsError: If ``corrections.toml`` is malformed or names an unknown table.
        ReleaseError: If ``core.dataset`` lacks ``'haushalt'``, an output folder
            already exists, or required release metadata is invalid.
    """
    actor = validate_released_by(released_by)
    require_idle_connection(connection)

    local_timestamp = datetime.now().astimezone() if released_at is None else released_at
    label_date = local_timestamp.date().isoformat()
    timestamp = ensure_utc(local_timestamp)
    all_corrections = (
        load_corrections(instance.root, instance=instance)
        if corrections is None
        else tuple(corrections)
    )
    validate_corrections(all_corrections, instance)
    all_topics = load_topics_config(instance.root) if topics is None else tuple(topics)
    hold_backs = tuple(item for item in all_corrections if isinstance(item, HoldBack))
    refiles = tuple(item for item in all_corrections if isinstance(item, Refile))
    amends = tuple(item for item in all_corrections if isinstance(item, Amend))
    assigns = tuple(item for item in all_corrections if isinstance(item, Assign))
    supplement_units = tuple(item for item in all_corrections if isinstance(item, SupplementUnit))
    tax_overview_columns = tuple(
        item for item in all_corrections if isinstance(item, TaxOverviewColumn)
    )
    tax_overview_cells = tuple(
        item for item in all_corrections if isinstance(item, TaxOverviewCell)
    )
    zero_tables = tuple(item for item in all_corrections if isinstance(item, ZeroTable))

    staging_dir: Path | None = None
    target_dir: Path | None = None
    try:
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SET LOCAL ROLE malenter_release")
            licence = _fetch_dataset_licence(cur, instance.root)
            area_name = _fetch_area_name(cur, instance)
            loaded_plans = _fetch_current_plans(cur, instance.area.ars)
            loaded_supplements = _fetch_current_supplements(cur, instance.area.ars)
            evaluated = _evaluate_plans(
                cur,
                loaded_plans,
                instance,
                hold_backs,
                refiles,
                amends,
                assigns,
                loaded_supplements,
                supplement_units,
                zero_tables=zero_tables,
            )
            passing = [item for item in evaluated if item.summary.released]
            summaries = tuple(item.summary for item in evaluated)

            if not passing:
                return ReleaseResult(
                    released=False,
                    release_id=None,
                    label=None,
                    released_at=None,
                    released_by=actor,
                    licence=licence,
                    note=note,
                    out_dir=None,
                    plans=summaries,
                )

            applied_supp_loads = [
                supp_item
                for supp_item in loaded_supplements
                if any(
                    app.document_sha256 == supp_item.sha256
                    for item in passing
                    for app in item.summary.applied_supplements
                )
            ]
            _require_post_0039_schedule_loads(
                [item.loaded for item in passing],
                applied_supp_loads,
            )

            label = _next_release_label(cur, label_date)
            release_id = insert_release_rows(
                cur,
                dataset_id=DATASET_ID,
                label=label,
                released_at=timestamp,
                released_by=actor,
                licence=licence,
                ars=instance.area.ars,
                area_name=area_name,
                note=note,
            )
            source_doc_ids = [item.loaded.document_id for item in passing] + [
                supp.document_id for item in passing for supp in item.summary.applied_supplements
            ]
            account_figures: list[AccountFiguresSummary] = []
            for item in passing:
                _insert_published_plan(
                    cur,
                    release_id=release_id,
                    ars=instance.area.ars,
                    instance=instance,
                    evaluated=item,
                )
                if item.loaded.kind == "annual_accounts":
                    continue
                figures, figure_doc_ids = attach_account_figures(
                    cur,
                    release_id=release_id,
                    ars=instance.area.ars,
                    plan_year=item.loaded.plan_year,
                    plan_sha256s=[
                        item.loaded.sha256,
                        *(app.document_sha256 for app in item.summary.applied_supplements),
                    ],
                    applied_supplements=[
                        app.supplement for app in item.summary.applied_supplements
                    ],
                )
                if figures is not None:
                    account_figures.append(figures)
                    source_doc_ids.extend(figure_doc_ids)
            insert_release_sources_for_documents(
                cur,
                release_id,
                source_doc_ids,
            )

            accounts_by_year = {
                item.loaded.plan_year: (
                    item.loaded.sha256,
                    item.summary.totals,
                    item.accounts_cents_totals or {},
                )
                for item in passing
                if item.loaded.kind == "annual_accounts"
            }
            accounts_checks = compute_accounts_checks(
                accounts_by_year,
                [item.summary for item in passing if item.loaded.kind != "annual_accounts"],
            )
            _insert_accounts_checks(cur, release_id=release_id, checks=accounts_checks)

            supp_load_by_key = {
                (s.plan_year, s.supplement, s.sha256): s.load_id for s in loaded_supplements
            }
            tax_load_sources: list[tuple[int, str, int, int | None, str, str]] = []
            for item in passing:
                if item.loaded.kind != "annual_accounts":
                    tax_load_sources.append(
                        (
                            item.loaded.load_id,
                            item.loaded.kind,
                            item.loaded.plan_year,
                            None,
                            item.loaded.sha256,
                            item.loaded.title,
                        )
                    )
                for supp in item.summary.applied_supplements:
                    supp_load_id = supp_load_by_key.get(
                        (supp.plan_year, supp.supplement, supp.document_sha256)
                    )
                    if supp_load_id is not None:
                        tax_load_sources.append(
                            (
                                supp_load_id,
                                "supplementary_budget",
                                supp.plan_year,
                                supp.supplement,
                                supp.document_sha256,
                                supp.title,
                            )
                        )
            loaded_tax_tables = _fetch_load_tax_overviews(cur, tax_load_sources)
            accounts_single_items = (
                _fetch_accounts_single_accounts(
                    cur,
                    [
                        (item.loaded.load_id, item.loaded.plan_year, item.loaded.sha256)
                        for item in passing
                        if item.loaded.kind == "annual_accounts"
                    ],
                )
                if loaded_tax_tables
                else {}
            )
            tax_reconciled = reconcile_tax_overviews(
                loaded_tax_tables,
                accounts_by_year=accounts_single_items,
                column_corrections=tax_overview_columns,
                cell_corrections=tax_overview_cells,
                ars=instance.area.ars,
                profile=instance.profile,
            )
            _insert_published_tax_overview(
                cur,
                release_id=release_id,
                ars=instance.area.ars,
                rows=tax_reconciled.rows,
                corrections=tax_reconciled.corrections,
            )
            amounts_rows, units_rows, documents_rows = _fetch_published_export_rows(cur, release_id)
            whole_budget_levels = frozenset(
                (OVERALL_PLAN_UNIT.level, ACCOUNTS_UNIT.level, *instance.root_levels)
            )
            snapshot_held_by_doc: dict[tuple[int, str], list[HeldBackRow]] = {}
            snapshot_corr_by_doc: dict[tuple[int, str], list[CorrectionRow]] = {}
            for item in passing:
                doc_key = (item.loaded.plan_year, item.loaded.sha256.strip())
                if item.summary.held_back_tables:
                    snapshot_held_by_doc[doc_key] = [
                        HeldBackRow(
                            unit_slug=h.unit_slug,
                            level=h.level,
                            key=h.key,
                            unit_name=h.unit_name,
                            statement=h.statement,
                            part=h.part,
                            reason=h.reason,
                            note_en=h.note_en,
                        )
                        for h in sorted(
                            item.summary.held_back_tables,
                            key=lambda h: (h.unit_slug, h.statement, h.part),
                        )
                    ]
                corr_list = _correction_rows_from_summary(
                    item.summary,
                    whole_budget_levels=whole_budget_levels,
                )
                if corr_list:
                    snapshot_corr_by_doc[doc_key] = corr_list
            snapshot = _build_snapshot_for_income_checks(
                cur,
                release_id=release_id,
                label=label,
                released_at=timestamp,
                licence=licence,
                ars=instance.area.ars,
                area_name=area_name,
                note=note,
                amounts_rows=amounts_rows,
                units_rows=units_rows,
                documents_rows=documents_rows,
                tax_rows=tax_reconciled.rows,
                tax_corrections=tax_reconciled.corrections,
                profile=instance.profile,
                held_back_by_doc=snapshot_held_by_doc,
                corrections_by_doc=snapshot_corr_by_doc,
            )
            accounts_column_checks = (
                compute_accounts_column_checks(
                    documents=snapshot.documents,
                    amounts=snapshot.amounts,
                )
                if snapshot is not None
                else ()
            )
            _insert_accounts_column_checks(
                cur,
                release_id=release_id,
                ars=instance.area.ars,
                checks=accounts_column_checks,
            )
            schedule_load_meta: list[tuple[int, str, int, int | None, str]] = [
                (
                    item.loaded.load_id,
                    item.loaded.kind,
                    item.loaded.plan_year,
                    item.loaded.supplement,
                    item.loaded.sha256,
                )
                for item in passing
            ]
            for supp_item in applied_supp_loads:
                schedule_load_meta.append(
                    (
                        supp_item.load_id,
                        "supplementary_budget",
                        supp_item.plan_year,
                        supp_item.supplement,
                        supp_item.sha256,
                    )
                )
            loaded_schedules = _fetch_loaded_schedules(cur, schedule_load_meta)
            fs_borrowing, fs_redemption = _extract_financial_statement_debt_flows(
                snapshot, instance.profile
            )
            fs_borrowing_by_plan, fs_redemption_by_plan = (
                _extract_financial_statement_debt_flows_by_plan(snapshot, instance.profile)
            )
            reconciled_schedules = reconcile_schedules(
                loaded_schedules,
                profile=instance.profile,
                financial_statement_borrowing=fs_borrowing,
                financial_statement_redemption=fs_redemption,
                financial_statement_borrowing_by_plan=fs_borrowing_by_plan,
                financial_statement_redemption_by_plan=fs_redemption_by_plan,
                row_key_aliases=instance.schedule_row_key_map(),
            )
            _insert_published_schedules(
                cur,
                release_id=release_id,
                ars=instance.area.ars,
                reconciled=reconciled_schedules,
            )
            cash_checks = (
                compute_cash_checks(
                    documents=snapshot.documents,
                    units=snapshot.units,
                    amounts=snapshot.amounts,
                    accounts_column_checks=accounts_column_checks,
                    supplement_overall=snapshot.supplement_overall,
                    profile=instance.profile,
                )
                if snapshot is not None
                else ()
            )
            _insert_cash_checks(
                cur,
                release_id=release_id,
                ars=instance.area.ars,
                checks=cash_checks,
            )
            if snapshot is not None:
                snapshot = replace(
                    snapshot,
                    cash_checks=cash_checks,
                    accounts_column_checks=accounts_column_checks,
                )
            income_checks = compute_income_checks(snapshot) if snapshot is not None else ()
            _insert_income_checks(cur, release_id=release_id, checks=income_checks)
            series_ctx = (
                _load_release_context(snapshot, instance.area.ars, include_department=True)
                if snapshot is not None
                else None
            )
            flow_checks = (
                compute_flow_checks(snapshot, context=series_ctx) if snapshot is not None else ()
            )
            _insert_flow_checks(cur, release_id=release_id, checks=flow_checks)
            investment_checks = (
                compute_investment_checks(snapshot, context=series_ctx)
                if snapshot is not None
                else ()
            )
            _insert_investment_checks(cur, release_id=release_id, checks=investment_checks)
            result_checks = (
                compute_result_checks(snapshot, context=series_ctx) if snapshot is not None else ()
            )
            _insert_result_checks(cur, release_id=release_id, checks=result_checks)
            supplement_checks = (
                compute_supplement_checks(snapshot, context=series_ctx)
                if snapshot is not None
                else ()
            )
            _insert_supplement_checks(cur, release_id=release_id, checks=supplement_checks)
            caveat_checks = (
                compute_caveat_checks(snapshot, context=series_ctx) if snapshot is not None else ()
            )
            _insert_caveat_checks(cur, release_id=release_id, checks=caveat_checks)
            try:
                lens_unit_checks = (
                    compute_lens_unit_checks(snapshot) if snapshot is not None else ()
                )
            except ValueError as exc:
                raise ReleaseError(str(exc)) from exc
            _insert_lens_unit_checks(cur, release_id=release_id, checks=lens_unit_checks)
            topics_validated = True
            if all_topics or instance.questions:
                topics_validated = (
                    validate_topics_against_release(
                        all_topics, snapshot, question_slots=instance.questions
                    )
                    if snapshot is not None
                    else False
                )
            _insert_published_topics(
                cur,
                release_id=release_id,
                ars=instance.area.ars,
                topics=all_topics,
                question_slots=instance.questions,
            )

            if out_dir is not None:
                tax_overview_csv_rows = [
                    (
                        r.ars,
                        pos,
                        r.line_code,
                        r.section,
                        r.is_total,
                        r.label,
                        r.fiscal_year,
                        r.kind,
                        r.amount_eur,
                        r.precision_eur,
                        r.source_kind,
                        r.source_plan_year,
                        r.source_supplement,
                        r.document_sha256,
                        r.page,
                        r.selected,
                        r.footnote,
                        serialize_calculated_sources(r.calculated_sources),
                    )
                    for pos, r in enumerate(tax_reconciled.rows, 1)
                ]
                released_held_back = [
                    held for item in passing for held in item.summary.held_back_tables
                ]
                released_held_back_supplements = [
                    held for item in passing for held in item.summary.held_back_supplements
                ]
                released_refiled = [
                    entry for item in passing for entry in item.summary.refiled_tables
                ]
                released_amended = [
                    entry for item in passing for entry in item.summary.amended_cells
                ]
                released_zeroed = [
                    entry for item in passing for entry in item.summary.zeroed_tables
                ]
                released_assigned = [
                    entry for item in passing for entry in item.summary.assigned_codes
                ]
                released_supplements = [
                    supp for item in passing for supp in item.summary.applied_supplements
                ]
                released_supplement_units = [
                    su for supp in released_supplements for su in supp.paired_units
                ]
                released_tax_unreadable = [
                    *(
                        {
                            "plan_year": item.loaded.plan_year,
                            "supplement": item.loaded.supplement,
                            "document": item.loaded.sha256,
                            "title": item.loaded.title,
                            "page": int(u["page"]),
                            "reason": str(u["reason"]),
                        }
                        for item in passing
                        for u in item.loaded.tax_overview_unreadable
                    ),
                    *(
                        {
                            "plan_year": supp.plan_year,
                            "supplement": supp.supplement,
                            "document": supp.document_sha256,
                            "title": supp.title,
                            "page": int(u["page"]),
                            "reason": str(u["reason"]),
                        }
                        for supp in released_supplements
                        for u in supp.tax_overview_unreadable
                    ),
                ]
                released_skipped_pages = [
                    *(
                        {
                            "plan_year": item.loaded.plan_year,
                            "supplement": item.loaded.supplement,
                            "document": item.loaded.sha256,
                            "title": item.loaded.title,
                            "page": int(s["page"]),
                            "reason": str(s["reason"]),
                        }
                        for item in passing
                        for s in item.loaded.skipped_pages
                    ),
                    *(
                        {
                            "plan_year": supp.plan_year,
                            "supplement": supp.supplement,
                            "document": supp.document_sha256,
                            "title": supp.title,
                            "page": int(s["page"]),
                            "reason": str(s["reason"]),
                        }
                        for supp in released_supplements
                        for s in supp.skipped_pages
                    ),
                ]
                released_outlined_pages = [
                    *(
                        {
                            "plan_year": item.loaded.plan_year,
                            "supplement": item.loaded.supplement,
                            "document": item.loaded.sha256,
                            "title": item.loaded.title,
                            "pages": list(item.loaded.outlined_pages),
                        }
                        for item in passing
                        if item.loaded.outlined_pages
                    ),
                    *(
                        {
                            "plan_year": supp.plan_year,
                            "supplement": supp.supplement,
                            "document": supp.document_sha256,
                            "title": supp.title,
                            "pages": list(supp.outlined_pages),
                        }
                        for supp in released_supplements
                        if supp.outlined_pages
                    ),
                ]
                released_tax_omitted = [
                    {
                        "plan_year": py,
                        "supplement": sp,
                        "page": pg,
                        "reason": reason,
                    }
                    for py, sp, pg, reason in tax_reconciled.skipped_tables
                ]
                released_schedules_unreadable = [
                    *(
                        {
                            "plan_year": item.loaded.plan_year,
                            "supplement": item.loaded.supplement,
                            "document": item.loaded.sha256,
                            "title": item.loaded.title,
                            "page": None if u.get("page") is None else int(u["page"]),
                            **(
                                {"page_end": int(u["page_end"])}
                                if u.get("page_end") is not None
                                else {}
                            ),
                            "schedule": str(u["schedule"]),
                            "reason": str(u["reason"]),
                        }
                        for item in passing
                        for u in item.loaded.schedules_unreadable
                    ),
                    *(
                        {
                            "plan_year": supp.plan_year,
                            "supplement": supp.supplement,
                            "document": supp.document_sha256,
                            "title": supp.title,
                            "page": None if u.get("page") is None else int(u["page"]),
                            **(
                                {"page_end": int(u["page_end"])}
                                if u.get("page_end") is not None
                                else {}
                            ),
                            "schedule": str(u["schedule"]),
                            "reason": str(u["reason"]),
                        }
                        for supp in released_supplements
                        for u in supp.schedules_unreadable
                    ),
                ]
                schedule_tables_csv_rows = [
                    schedule_table_csv_row(instance.area.ars, t)
                    for t in reconciled_schedules.tables
                ]
                schedules_csv_rows = [
                    schedule_amount_csv_row(instance.area.ars, a)
                    for a in reconciled_schedules.amounts
                ]
                schedule_checks_csv_rows = (
                    [
                        schedule_check_csv_row(instance.area.ars, c)
                        for c in reconciled_schedules.checks
                    ]
                    if reconciled_schedules.tables
                    else []
                )
                staging_dir, target_dir = _stage_release_files(
                    out_dir,
                    label=label,
                    released_at=timestamp,
                    licence=licence,
                    ars=instance.area.ars,
                    area_name=area_name,
                    note=note,
                    amounts_rows=amounts_rows,
                    units_rows=units_rows,
                    documents_rows=documents_rows,
                    project_name=instance.project_name,
                    held_back=released_held_back,
                    held_back_supplements=released_held_back_supplements,
                    refiled=released_refiled,
                    amended=released_amended,
                    zeroed_tables=released_zeroed,
                    assigned=released_assigned,
                    supplements=released_supplements,
                    supplement_units=released_supplement_units,
                    tax_overview_rows=tax_overview_csv_rows,
                    tax_overview_corrections=tax_reconciled.corrections,
                    tax_overview_accounts_diffs=tax_reconciled.accounts_diffs,
                    tax_overview_unreadable=released_tax_unreadable,
                    schedule_tables_rows=schedule_tables_csv_rows,
                    schedules_rows=schedules_csv_rows,
                    schedule_checks_rows=schedule_checks_csv_rows,
                    schedules_unreadable=released_schedules_unreadable,
                    account_figures=account_figures,
                    skipped_pages=released_skipped_pages,
                    outlined_pages=released_outlined_pages,
                    tax_overview_omitted=released_tax_omitted,
                    spec_tables_dir=spec_tables_dir,
                )
    except Exception:
        if staging_dir is not None:
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    written_dir: Path | None = None
    if staging_dir is not None and target_dir is not None:
        written_dir = commit_staged_dir(
            staging_dir,
            target_dir,
            label=label,
            release_id=release_id,
        )

    return ReleaseResult(
        released=True,
        release_id=release_id,
        label=label,
        released_at=timestamp,
        released_by=actor,
        licence=licence,
        note=note,
        out_dir=written_dir,
        plans=summaries,
        accounts_checks=accounts_checks,
        income_checks=income_checks,
        flow_checks=flow_checks,
        investment_checks=investment_checks,
        result_checks=result_checks,
        supplement_checks=supplement_checks,
        caveat_checks=caveat_checks,
        lens_unit_checks=lens_unit_checks,
        cash_checks=cash_checks,
        accounts_column_checks=accounts_column_checks,
        topics_count=len(all_topics),
        topics_validated=topics_validated,
        tax_overview_rows=len(tax_reconciled.rows),
        tax_overview_corrections=tax_reconciled.corrections,
        tax_overview_accounts_diffs=tax_reconciled.accounts_diffs,
        tax_overview_skipped=tax_reconciled.skipped_tables,
        tax_overview_unapplied=tax_reconciled.unapplied_corrections,
        tax_overview_uncompared=tax_reconciled.uncompared_lines,
        tax_overview_classified_unlabeled=tax_reconciled.classified_unlabeled,
        schedule_tables=len(reconciled_schedules.tables),
        schedule_checks=len(reconciled_schedules.checks),
        account_figures=tuple(account_figures),
    )


def _format_mismatch_lines(mismatches: Sequence[UnitMismatch]) -> list[str]:
    lines: list[str] = []
    for unit_err in mismatches:
        key_part = f" {unit_err.unit.key}" if unit_err.unit.key else ""
        for col_err in unit_err.mismatches:
            col_year = (
                "" if col_err.column.fiscal_year is None else f" {col_err.column.fiscal_year}"
            )
            lines.append(
                f"    - {unit_err.unit.level}{key_part} ({unit_err.unit.slug}) "
                f"[{col_err.column.kind}{col_year}]: "
                f"printed (income={col_err.printed.income}, "
                f"expenses={col_err.printed.expenses}, "
                f"result={col_err.printed.result}), "
                f"leaves (income={col_err.computed.income}, "
                f"expenses={col_err.computed.expenses}, "
                f"result={col_err.computed.result}), "
                f"tolerance {col_err.tolerance} EUR ({col_err.leaf_count} leaves)"
            )
    return lines


def format_release_summary(result: ReleaseResult) -> str:
    """Format a human-readable operator summary of one release run."""
    lines: list[str] = []
    released_count = sum(1 for plan in result.plans if plan.released)
    if result.released and result.label is not None:
        dest = f" -> {result.out_dir}" if result.out_dir is not None else ""
        lines.append(
            f"release {result.label} (id {result.release_id}): "
            f"{released_count} of {len(result.plans)} plan(s) released{dest}"
        )
    else:
        lines.append(f"no release written: 0 of {len(result.plans)} plan(s) released")

    for plan in result.plans:
        status = "released" if plan.released else f"not released ({plan.rejection_reason})"
        blocking: tuple[UnitMismatch, ...] = ()
        other_year: tuple[UnitMismatch, ...] = ()
        if plan.kind == "annual_accounts":
            lines.append(
                f"accounts {plan.plan_year} [{status}]: "
                f"{plan.tables_released} tables released, {len(plan.held_back_tables)} held back"
            )
        else:
            blocking, other_year = _split_structure_mismatches(
                plan.structure_mismatches, plan.plan_year
            )
            verdict = "ok" if not blocking else f"failed ({len(blocking)} unit(s) off)"
            lines.append(
                f"plan {plan.plan_year} [{status}]: {plan.units} units, "
                f"{plan.tables_released} tables released, {len(plan.held_back_tables)} held back, "
                f"structure check: {verdict}"
            )
        if plan.plan_year_totals is not None:
            totals = plan.plan_year_totals
            lines.append(
                f"  totals {plan.plan_year}: income {totals.income} EUR, "
                f"expenses {totals.expenses} EUR, result {totals.result} EUR"
            )
        else:
            lines.append(f"  totals {plan.plan_year}: none")

        if plan.refiled_tables:
            lines.append("  refiled:")
            for ref in plan.refiled_tables:
                lines.append(
                    f"    - page {ref.page} ({ref.statement}): "
                    f"{ref.from_unit_slug} -> {ref.to_unit_slug}: {ref.reason}"
                )

        if plan.amended_cells:
            lines.append("  amended:")
            for am in plan.amended_cells:
                item_part = f" item {am.item}" if am.item is not None else ""
                printed_part = "blank" if am.printed is None else str(am.printed)
                lines.append(
                    f"    - {am.unit_slug} ({am.statement} p.{am.page} row {am.row}{item_part} "
                    f"col {am.column}): {printed_part} -> {am.corrected}: {am.note}"
                )

        if plan.zeroed_tables:
            lines.append("  zeroed:")
            for zt in plan.zeroed_tables:
                pages_str = ", ".join(str(p) for p in zt.pages)
                lines.append(
                    f"    - {zt.unit_slug} ({zt.statement} pp.{pages_str}, "
                    f"printed={zt.printed_source}): {zt.reason}"
                )

        if plan.assigned_codes:
            lines.append("  assigned:")
            for asgn in plan.assigned_codes:
                lines.append(f"    - {asgn.unit_slug} -> {asgn.code}: {asgn.reason}")

        if plan.applied_supplements:
            lines.append("  supplements applied:")
            for supp in plan.applied_supplements:
                lines.append(
                    f"    - supplement {supp.supplement} ({supp.title}): "
                    f"{supp.tables_count} tables, {supp.dropped_items} item(s) dropped"
                )

        if plan.held_back_supplements:
            lines.append("  supplements held back:")
            for held_supp in plan.held_back_supplements:
                lines.append(
                    f"    - supplement {held_supp.supplement} ({held_supp.title}): "
                    f"{held_supp.reason}"
                )

        if plan.held_back_tables:
            lines.append("  held back:")
            for held in plan.held_back_tables:
                key_part = f" {held.key}" if held.key else ""
                lines.append(
                    f"    - {held.level}{key_part} ({held.statement} part {held.part}): "
                    f"{held.reason}"
                )

        if plan.tax_overview_unreadable:
            lines.append("  unreadable tax overview:")
            for item in plan.tax_overview_unreadable:
                lines.append(f"    - page {item['page']}: {item['reason']}")

        if plan.skipped_pages:
            if len(plan.skipped_pages) <= 5:
                lines.append("  skipped statement pages:")
                for item in plan.skipped_pages:
                    lines.append(f"    - page {item['page']}: {item['reason']}")
            else:
                by_reason: dict[str, list[int]] = {}
                for item in plan.skipped_pages:
                    by_reason.setdefault(str(item["reason"]), []).append(int(item["page"]))
                lines.append(f"  skipped statement pages ({len(plan.skipped_pages)}):")
                for reason, pgs in by_reason.items():
                    sample = ", ".join(str(p) for p in pgs[:10])
                    suffix = " ..." if len(pgs) > 10 else ""
                    lines.append(f"    - {reason} ({len(pgs)} pages: {sample}{suffix})")

        if plan.outlined_pages:
            lines.append(
                f"  outlined pages ({len(plan.outlined_pages)}): "
                f"{', '.join(str(p) for p in plan.outlined_pages[:10])}"
                f"{' ...' if len(plan.outlined_pages) > 10 else ''}"
            )

        if plan.warnings:
            lines.append("  warnings:")
            for warning in plan.warnings:
                lines.append(f"    - {warning}")

        if plan.kind != "annual_accounts":
            if blocking:
                lines.append(f"  blocking structure mismatches ({len(blocking)} unit(s)):")
                lines.extend(_format_mismatch_lines(blocking))

            if other_year:
                lines.append(
                    f"  other-year structure differences ({len(other_year)} unit(s), not blocking):"
                )
                lines.extend(_format_mismatch_lines(other_year))

    if result.accounts_checks.previous_year or result.accounts_checks.plan_comparisons:
        lines.append("accounts cross-document checks:")
        for prev_chk in result.accounts_checks.previous_year:
            verdict = (
                "ok (0 cents)"
                if prev_chk.matches
                else (
                    f"mismatch (income {prev_chk.income_diff_cents:+d} ct, "
                    f"expenses {prev_chk.expenses_diff_cents:+d} ct, "
                    f"result {prev_chk.result_diff_cents:+d} ct)"
                )
            )
            lines.append(
                f"  - accounts {prev_chk.fiscal_year} vs {prev_chk.prior_year} "
                f"previous-year chain: {verdict}"
            )
        for cmp_chk in result.accounts_checks.plan_comparisons:
            lines.append(
                f"  - accounts {cmp_chk.fiscal_year} vs plan {cmp_chk.plan_year} "
                f"(plan - accounts): income {cmp_chk.income_diff_eur:+d} EUR, "
                f"expenses {cmp_chk.expenses_diff_eur:+d} EUR, "
                f"result {cmp_chk.result_diff_eur:+d} EUR"
            )

    if (
        result.tax_overview_rows
        or result.tax_overview_corrections
        or result.tax_overview_accounts_diffs
        or result.tax_overview_skipped
        or result.tax_overview_unapplied
        or result.tax_overview_uncompared
        or result.tax_overview_classified_unlabeled
    ):
        lines.append(
            f"tax overview (§ 6 Abs. 1 Nr. 1 GemHVO): {result.tax_overview_rows} rows released"
        )
        for corr in result.tax_overview_corrections:
            supp_part = f" supp {corr.source_supplement}" if corr.source_supplement else ""
            reason_part = f" [reason: {corr.reason}]" if corr.reason else ""
            lines.append(
                f"  - correction [{corr.kind}] plan {corr.source_plan_year}{supp_part} "
                f"p.{corr.page} col {corr.fiscal_year}: {corr.note}{reason_part}"
            )
        for diff in result.tax_overview_accounts_diffs:
            supp_part = f" supp {diff.source_supplement}" if diff.source_supplement else ""
            action = "accounts won" if diff.overridden else "noted"
            lines.append(
                f"  - accounts diff ({action}) plan {diff.source_plan_year}{supp_part} "
                f"p.{diff.page} {diff.fiscal_year} {diff.line_code} ({diff.account}): "
                f"printed {diff.printed_eur} EUR vs accounts {diff.accounts_eur} EUR "
                f"(diff {diff.diff_eur:+d} EUR)"
            )
        for py, sp, pg, reason in result.tax_overview_skipped:
            supp_part = f" supp {sp}" if sp else ""
            lines.append(f"  - skipped tax overview plan {py}{supp_part} p.{pg}: {reason}")
        for unapplied in result.tax_overview_unapplied:
            lines.append(f"  - unapplied correction (document not loaded): {unapplied}")
        for uncmp in result.tax_overview_uncompared:
            acct_part = f" ({uncmp.account})" if uncmp.account else ""
            lines.append(
                f"  - uncompared result line {uncmp.fiscal_year} {uncmp.line_code}{acct_part}: "
                f"{uncmp.reason}"
            )
        for py, sp, pg, fy, kind in result.tax_overview_classified_unlabeled:
            supp_part = f" supp {sp}" if sp else ""
            lines.append(
                f"  - unlabeled column classified plan {py}{supp_part} p.{pg} col {fy} -> {kind}"
            )

    if result.income_checks:
        counts = {"exact": 0, "rounding": 0, "mismatch": 0, "unverified": 0}
        for chk in result.income_checks:
            counts[chk.status] = counts.get(chk.status, 0) + 1
        lines.append(
            f"income row-sum checks: {len(result.income_checks)} rows "
            f"({counts['exact']} exact, {counts['rounding']} rounding, "
            f"{counts['mismatch']} mismatch, {counts['unverified']} unverified)"
        )
        for chk in result.income_checks:
            if chk.status != "mismatch":
                continue
            gap_str = f"{chk.gap_eur:+d} EUR" if chk.gap_eur is not None else "n/a"
            lines.append(
                f"  - mismatch {chk.fiscal_year} [{chk.view_basis}] "
                f"{chk.section}/{chk.slug_en}: "
                f"accounts sum {chk.accounts_sum_eur} EUR vs printed {chk.printed_row_eur} EUR "
                f"(gap {gap_str})"
            )

    if result.flow_checks:
        f_counts = {"ok": 0, "mismatch": 0, "other": 0}
        for fc in result.flow_checks:
            if fc.status in ("ok", "mismatch"):
                f_counts[fc.status] += 1
            else:
                f_counts["other"] += 1
        lines.append(
            f"money-flow checks: {len(result.flow_checks)} rows "
            f"({f_counts['ok']} ok, {f_counts['mismatch']} mismatch, {f_counts['other']} unavailable)"
        )
        for fc in result.flow_checks:
            if fc.status != "mismatch":
                continue
            lines.append(
                f"  - mismatch {fc.fiscal_year} [{fc.view_basis}] ({fc.source_kind}): "
                f"income gap {fc.income_gap_eur} EUR, expenses gap {fc.expenses_gap_eur} EUR"
            )

    if result.investment_checks:
        i_counts = {
            "exact": 0,
            "undistributed": 0,
            "exceeds_root": 0,
            "accounts_diff": 0,
            "unverified": 0,
        }
        for ic in result.investment_checks:
            i_counts[ic.status] = i_counts.get(ic.status, 0) + 1
        lines.append(
            f"investment unit-sum checks: {len(result.investment_checks)} rows "
            f"({i_counts['exact']} exact, {i_counts['undistributed']} undistributed, "
            f"{i_counts['exceeds_root']} exceeds_root, {i_counts['accounts_diff']} accounts_diff, "
            f"{i_counts['unverified']} unverified)"
        )
        fin_diff_count = sum(len(ic.whole_budget_diffs) for ic in result.investment_checks)
        if fin_diff_count:
            lines.append(f"whole-budget financial diffs: {fin_diff_count}")
            for ic in result.investment_checks:
                for diff in ic.whole_budget_diffs:
                    units_str = (
                        f"{diff['units_eur']} EUR" if diff.get("units_eur") is not None else "n/a"
                    )
                    lines.append(
                        f"  - diff {ic.fiscal_year} [{ic.view_basis}] {diff['field']}: "
                        f"units {units_str} vs printed {diff['printed_eur']} EUR "
                        f"(diff {diff['diff_eur']} EUR)"
                    )

    if result.result_checks:
        res_diff_count = sum(len(rc.whole_budget_diffs) for rc in result.result_checks)
        lines.append(
            f"whole-budget result checks: {len(result.result_checks)} rows ({res_diff_count} diffs)"
        )
        for rc in result.result_checks:
            for diff in rc.whole_budget_diffs:
                lines.append(
                    f"  - diff {rc.fiscal_year} [{rc.view_basis}] {diff['measure']}: "
                    f"units {diff['units_eur']} EUR vs printed {diff['printed_eur']} EUR "
                    f"(diff {diff['diff_eur']} EUR)"
                )

    if result.supplement_checks:
        supp_plans = [sc for sc in result.supplement_checks if sc.supplement_count > 0]
        s_verified = sum(1 for sc in supp_plans if sc.status == "verified")
        s_derived = sum(1 for sc in supp_plans if sc.status == "derived")
        lines.append(
            f"supplement checks: {len(result.supplement_checks)} plans "
            f"({len(supp_plans)} supplemented: {s_verified} verified, {s_derived} derived)"
        )
        for sc in supp_plans:
            lines.append(
                f"  - supplement {sc.plan_year} ({sc.supplement_count} applied): "
                f"status={sc.status}, result={sc.result_overall_status}, "
                f"financial={sc.financial_overall_status}, commitment={sc.commitment_status}, "
                f"{sc.changed_units_count} changed units ({sc.derived_units_count} derived), "
                f"{sc.changed_tables_count} tables, {sc.dropped_items_count} dropped accounts "
                f"({sc.tax_overview_changed_count} tax-overview changed, "
                f"{sc.tax_overview_unchanged_count} within rounding)"
            )

    if result.caveat_checks:
        total_corr = sum(c.total_corrections_count for c in result.caveat_checks)
        total_groups = sum(c.group_count for c in result.caveat_checks)
        root_imp = sum(
            c.root_result_affected_count + c.root_financial_affected_count
            for c in result.caveat_checks
        )
        root_sf = sum(
            c.root_result_short_changed_count + c.root_financial_short_changed_count
            for c in result.caveat_checks
        )
        hb_tot = sum(
            c.held_back_result_count + c.held_back_financial_count for c in result.caveat_checks
        )
        lines.append(
            f"caveat checks: {len(result.caveat_checks)} documents "
            f"({total_corr} corrections in {total_groups} groups, "
            f"{root_imp} root impacts / {root_sf} changing short form, "
            f"{hb_tot} held-back tables)"
        )

    if result.topics_count:
        status = "validated" if result.topics_validated else "not checked"
        lines.append(f"curated topics: {result.topics_count} {status}")

    for figures in result.account_figures:
        lines.append(
            f"account figures {figures.plan_year}: {figures.lines} account lines attached, "
            f"{figures.cells_matched} row figures matched "
            f"({figures.cells_without_supplement} without the supplement's change), "
            f"{len(figures.differences)} left to the printed plan"
        )
        for diff in figures.differences:
            lines.append(
                f"    - {diff.product} {diff.statement} {'/'.join(diff.account_groups)} "
                f"{diff.kind} {diff.fiscal_year}: released {diff.released_eur} EUR, "
                f"accounts {diff.accounts_cents / 100:.2f} EUR"
            )
        lines.extend(f"    - left out: {name}" for name in figures.left_out)
    return "\n".join(lines)


def incomplete_release_reasons(result: ReleaseResult) -> list[str]:
    """Return human-readable reasons why ``result`` is not a complete release, or ``[]``."""
    reasons: list[str] = []
    if not result.released or not result.plans:
        reasons.append(f"no plans were released (0 of {len(result.plans)} plan(s) released)")
        return reasons
    reasons.extend(
        f"account figures {figures.plan_year} left out: {name}"
        for figures in result.account_figures
        for name in figures.left_out
    )
    unreleased = [plan for plan in result.plans if not plan.released]
    if unreleased:
        released_count = len(result.plans) - len(unreleased)
        detail = ", ".join(
            f"{plan.plan_year} ({plan.rejection_reason})"
            if plan.rejection_reason
            else str(plan.plan_year)
            for plan in unreleased
        )
        reasons.append(
            f"Budget release left {len(unreleased)} plan(s) unreleased "
            f"({released_count} of {len(result.plans)} plan(s) released: {detail})."
        )
    held_supps = [held_supp for plan in result.plans for held_supp in plan.held_back_supplements]
    if held_supps:
        detail = ", ".join(
            f"plan {s.plan_year} supplement {s.supplement} ({s.reason})" for s in held_supps
        )
        reasons.append(
            f"Budget release held back {len(held_supps)} supplementary budget(s): {detail}."
        )
    return reasons


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m haushalt.release",
        description="Release checked budget plans into published and write the dataset files.",
    )
    parser.add_argument(
        "--instance",
        type=Path,
        required=True,
        help="Path to the instance directory (containing instance.toml and optional corrections.toml).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output root directory; dataset files are written into <out>/haushalt/<label>/.",
    )
    parser.add_argument(
        "--note",
        default=None,
        help="Optional release note describing what changed since the previous release.",
    )
    parser.add_argument(
        "--released-by",
        required=True,
        help="Name of the person releasing this version (recorded in core.release).",
    )
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help=(
            "Exit non-zero if any loaded plan was left unreleased, any supplementary "
            "budget was held back, or zero plans were released."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``python -m haushalt.release`` CLI.

    Args:
        argv: Argument vector without program name; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` when the release succeeds (and is complete when
        ``--require-complete`` is passed), ``1`` otherwise or on error.
    """
    args = _build_parser().parse_args(argv)
    try:
        actor = args.released_by.strip()
        if not actor:
            msg = "released_by must be a non-empty string"
            raise ReleaseError(msg)
        instance = load_instance(args.instance)
        corrections = load_corrections(args.instance, instance=instance)
        url = config.database_url()
        conninfo = db.psycopg_url(url)
        with psycopg.connect(conninfo) as conn:
            result = release(
                conn,
                instance,
                out_dir=args.out,
                note=args.note,
                released_by=actor,
                corrections=corrections,
            )
    except (
        config.ConfigError,
        InstanceConfigError,
        TopicsConfigError,
        TopicsValidationError,
        CorrectionsError,
        ReleaseError,
        psycopg.Error,
        OSError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(format_release_summary(result))
    if not result.released:
        return 1
    if args.require_complete:
        reasons = incomplete_release_reasons(result)
        if reasons:
            for reason in reasons:
                print(f"error: {reason}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
