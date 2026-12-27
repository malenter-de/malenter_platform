"""Mapping, release reconciliation, proof checks, and read-API builder for statutory schedules.

Stores statutory budget schedules (debt, reserves, maturities, cash-flow memos,
and future schedules) in their own internal and published tables without
touching core budget statement amounts or totals.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from haushaltsrecht import StateProfile
from malenter.schedule_reading import ScheduleRefusalError, ScheduleTable
from malenter.schedule_reading import format_decimal as _fmt_decimal

__all__ = [
    "FINANZSTATISTIK_DIFFERENCE_SENTENCE",
    "SCHEDULES_CSV_COLUMNS",
    "SCHEDULE_CHECKS_CSV_COLUMNS",
    "SCHEDULE_CHECK_REFREEZE_HINT",
    "SCHEDULE_TABLES_CSV_COLUMNS",
    "LoadedScheduleAmount",
    "LoadedScheduleCheck",
    "LoadedScheduleRow",
    "LoadedScheduleTable",
    "MappedScheduleAmount",
    "MappedScheduleRow",
    "MappedScheduleSumCheck",
    "MappedScheduleTable",
    "PublishedScheduleAmountRow",
    "PublishedScheduleCheckRow",
    "PublishedScheduleRowMeta",
    "PublishedScheduleTableRow",
    "ReconciledSchedules",
    "build_schedules_answer",
    "compute_debt_per_resident",
    "map_schedules",
    "reconcile_schedules",
    "schedule_table_csv_row",
]

SCHEDULE_CHECK_REFREEZE_HINT = (
    "This release or its underlying loads predate published.haushalt_schedule_check "
    "(migration 0039). Re-run `just budget-load`, `just budget-release`, and "
    "`just budget-freeze` before freezing or building."
)

FINANZSTATISTIK_DIFFERENCE_SENTENCE = (
    "Budget schedule debt per resident divides the municipality's own statutory schedule debt "
    "(audited accounts before plan where both name the figure) by the platform's released "
    "bevoelkerung population on 31 December of the preceding year, or the latest earlier date "
    "it holds, whereas finanzstatistik reports the scope of debt and the denominator of the "
    "external source each of its series names."
)

SCHEDULE_TABLES_CSV_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "schedule",
    "legal_reference",
    "title",
    "source_kind",
    "source_plan_year",
    "source_supplement",
    "document_sha256",
    "pages",
    "source_lines",
    "unit_eur",
    "is_empty_notice",
    "empty_notice_text",
    "check_status",
    "check_notes",
    "footnotes",
)

SCHEDULES_CSV_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "schedule",
    "row_key",
    "printed_label",
    "section",
    "is_total",
    "column_meaning",
    "basis",
    "basis_inferred",
    "fiscal_year",
    "as_of_date",
    "maturity_year",
    "maturity_open_ended",
    "amount",
    "unit",
    "precision_eur",
    "source_kind",
    "source_plan_year",
    "source_supplement",
    "document_sha256",
    "page",
    "source_line",
    "selected",
    "footnote",
)

SCHEDULE_CHECKS_CSV_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "schedule",
    "check_kind",
    "subject",
    "fiscal_year",
    "as_of_date",
    "status",
    "expected_amount",
    "observed_amount",
    "diff_amount",
    "tolerance",
    "unit",
    "source_kind",
    "source_plan_year",
    "source_supplement",
    "document_sha256",
    "page",
    "source_line",
    "other_schedule",
    "other_document_sha256",
    "other_page",
    "observed_basis",
    "expected_basis",
    "note",
    "note_en",
)


def schedule_table_csv_row(ars: str, row: PublishedScheduleTableRow) -> tuple[Any, ...]:
    """Serialise one published schedule table in ``SCHEDULE_TABLES_CSV_COLUMNS`` order."""
    return (
        ars,
        row.position,
        row.schedule,
        row.legal_reference,
        row.title,
        row.source_kind,
        row.source_plan_year,
        row.source_supplement,
        row.document_sha256,
        row.pages,
        row.source_lines,
        row.unit_eur,
        row.is_empty_notice,
        row.empty_notice_text,
        row.check_status,
        row.check_notes,
        dict(row.footnotes) if row.footnotes else None,
    )


def schedule_amount_csv_row(ars: str, row: PublishedScheduleAmountRow) -> tuple[Any, ...]:
    """Serialise one published schedule amount in ``SCHEDULES_CSV_COLUMNS`` order."""
    return (
        ars,
        row.position,
        row.schedule,
        row.row_key,
        row.printed_label,
        row.section,
        row.is_total,
        row.column_meaning,
        row.basis,
        row.basis_inferred,
        row.fiscal_year,
        row.as_of_date,
        row.maturity_year,
        row.maturity_open_ended,
        row.amount,
        row.unit,
        row.precision_eur,
        row.source_kind,
        row.source_plan_year,
        row.source_supplement,
        row.document_sha256,
        row.page,
        row.source_line,
        row.selected,
        row.footnote,
    )


def schedule_check_csv_row(ars: str, row: PublishedScheduleCheckRow) -> tuple[Any, ...]:
    """Serialise one published schedule check in ``SCHEDULE_CHECKS_CSV_COLUMNS`` order."""
    return (
        ars,
        row.position,
        row.schedule,
        row.check_kind,
        row.subject,
        row.fiscal_year,
        row.as_of_date,
        row.status,
        row.expected_amount,
        row.observed_amount,
        row.diff_amount,
        row.tolerance,
        row.unit,
        row.source_kind,
        row.source_plan_year,
        row.source_supplement,
        row.document_sha256,
        row.page,
        row.source_line,
        row.other_schedule,
        row.other_document_sha256,
        row.other_page,
        row.observed_basis,
        row.expected_basis,
        row.note,
        row.note_en,
    )


# --- Mapping (Reading -> internal haushalt.schedule_* tables) ----------------


@dataclass(frozen=True)
class MappedScheduleAmount:
    """One cell mapped for ``haushalt.schedule_amount``."""

    column_meaning: str
    basis: str | None
    basis_inferred: bool
    fiscal_year: int | None
    as_of_date: date | None
    maturity_year: int | None
    maturity_open_ended: bool
    amount: Decimal
    unit: str
    precision_eur: int | None
    footnote_marks: tuple[str, ...]
    page: int | None
    source_line: int | None


@dataclass(frozen=True)
class MappedScheduleRow:
    """One semantic row mapped for ``haushalt.schedule_row``."""

    position: int
    row_key: str
    printed_label: str | None
    section: str | None
    is_total: bool
    page: int | None
    source_line: int | None
    amounts: tuple[MappedScheduleAmount, ...]


@dataclass(frozen=True)
class MappedScheduleSumCheck:
    """One printed-sum check mapped for ``haushalt.schedule_sum_check``."""

    check_kind: str
    subject: str
    fiscal_year: int | None
    printed_value: Decimal
    computed_value: Decimal
    tolerance: Decimal
    status: str
    page: int | None
    source_line: int | None
    note: str | None


@dataclass(frozen=True)
class MappedScheduleTable:
    """One schedule table mapped for ``haushalt.schedule_table``."""

    schedule: str
    legal_reference: str
    title: str
    pages: tuple[int, ...]
    source_lines: tuple[int, ...]
    unit_eur: int | None
    is_empty_notice: bool
    empty_notice_text: str | None
    check_status: str
    check_notes: str | None
    footnotes_json: str | None
    rows: tuple[MappedScheduleRow, ...]
    sum_checks: tuple[MappedScheduleSumCheck, ...]


def _parse_iso_date(raw: str | None) -> date | None:
    if raw is None or not raw.strip():
        return None
    return date.fromisoformat(raw.strip())


def _int_eur(val: Decimal, unit: str) -> int | None:
    if unit != "EUR":
        return None
    return int(val.quantize(Decimal("1")))


def _resolve_row_key_alias(
    schedule: str,
    row_key: str,
    printed_label: str | None,
    row_key_aliases: Mapping[str, Mapping[str, str]] | None,
) -> str:
    if not row_key_aliases or not printed_label:
        return row_key
    sched_map = row_key_aliases.get(schedule)
    if not sched_map:
        return row_key
    norm = " ".join(printed_label.split()).lower()
    return sched_map.get(norm, row_key)


def map_schedules(
    tables: Sequence[ScheduleTable],
    *,
    profile: StateProfile,
    row_key_aliases: Mapping[str, Mapping[str, str]] | None = None,
) -> tuple[MappedScheduleTable, ...]:
    """Validate and map reader :class:`ScheduleTable` objects for database loading."""
    mapped: list[MappedScheduleTable] = []
    seen_schedules: set[str] = set()
    for tbl in tables:
        if tbl.schedule in seen_schedules:
            continue
        seen_schedules.add(tbl.schedule)
        if profile.schedule_forms and tbl.schedule not in profile.schedule_forms:
            msg = f"Schedule {tbl.schedule!r} is not declared on state profile {profile.code!r}."
            raise ScheduleRefusalError(
                msg,
                reason_code="undeclared_schedule",
                detail_de="unbekannte Pflichtübersicht im Landesprofil.",
            )

        # Group flat ScheduleRow cells by stable row_key preserving first-seen row_order
        rows_by_key: dict[str, list[Any]] = {}
        row_meta: dict[str, tuple[int, str | None, str | None, bool, int | None, int | None]] = {}
        for cell in tbl.rows:
            resolved_key = _resolve_row_key_alias(
                tbl.schedule, cell.row_key, cell.printed_label, row_key_aliases
            )
            if resolved_key not in rows_by_key:
                rows_by_key[resolved_key] = []
                row_meta[resolved_key] = (
                    cell.row_order,
                    cell.printed_label,
                    cell.section,
                    cell.is_total,
                    cell.page,
                    cell.source_line,
                )
            rows_by_key[resolved_key].append(cell)

        ordered_keys = sorted(rows_by_key, key=lambda k: (row_meta[k][0], k))
        mapped_rows: list[MappedScheduleRow] = []
        for pos, rkey in enumerate(ordered_keys, start=1):
            _ord, printed_label, section, is_total, rpage, rline = row_meta[rkey]
            seen_cell_keys: set[tuple[Any, ...]] = set()
            mapped_amounts: list[MappedScheduleAmount] = []
            for cell in rows_by_key[rkey]:
                as_of_dt = _parse_iso_date(cell.as_of_date)
                ckey = (
                    cell.column_meaning,
                    cell.basis,
                    cell.fiscal_year,
                    as_of_dt,
                    cell.maturity_year,
                    cell.maturity_open_ended,
                )
                if ckey in seen_cell_keys:
                    msg = (
                        f"Schedule {tbl.schedule!r} row {rkey!r} contains duplicate cell "
                        f"key {ckey!r} (page {cell.page})."
                    )
                    raise ScheduleRefusalError(
                        msg,
                        reason_code="duplicate_cell",
                        detail_de="doppelte Tabellenzelle beim Einlesen.",
                    )
                seen_cell_keys.add(ckey)
                mapped_amounts.append(
                    MappedScheduleAmount(
                        column_meaning=cell.column_meaning,
                        basis=cell.basis,
                        basis_inferred=cell.basis_inferred,
                        fiscal_year=cell.fiscal_year,
                        as_of_date=as_of_dt,
                        maturity_year=cell.maturity_year,
                        maturity_open_ended=cell.maturity_open_ended,
                        amount=cell.amount,
                        unit=cell.unit,
                        precision_eur=cell.precision_eur,
                        footnote_marks=tuple(cell.footnote_marks),
                        page=cell.page,
                        source_line=cell.source_line,
                    )
                )
            mapped_rows.append(
                MappedScheduleRow(
                    position=pos,
                    row_key=rkey,
                    printed_label=printed_label,
                    section=section,
                    is_total=is_total,
                    page=rpage,
                    source_line=rline,
                    amounts=tuple(mapped_amounts),
                )
            )

        seen_chk_keys: set[tuple[str, str]] = set()
        mapped_checks: list[MappedScheduleSumCheck] = []
        for chk in tbl.checks:
            ck = (chk.check_kind, chk.subject)
            if ck in seen_chk_keys:
                msg = (
                    f"Schedule {tbl.schedule!r} contains duplicate sum check "
                    f"{ck!r} (page {chk.page})."
                )
                raise ScheduleRefusalError(
                    msg,
                    reason_code="duplicate_check",
                    detail_de="doppelte Summenprüfung beim Einlesen.",
                )
            seen_chk_keys.add(ck)
            mapped_checks.append(
                MappedScheduleSumCheck(
                    check_kind=chk.check_kind,
                    subject=chk.subject,
                    fiscal_year=chk.fiscal_year,
                    printed_value=chk.printed_value,
                    computed_value=chk.computed_value,
                    tolerance=chk.tolerance,
                    status=chk.status,
                    page=chk.page,
                    source_line=chk.source_line,
                    note=chk.note,
                )
            )

        note_parts = [*tbl.problems, *tbl.notes]
        check_notes = "; ".join(note_parts) if note_parts else None
        footnotes_json = (
            json.dumps(tbl.footnotes, sort_keys=True, ensure_ascii=False) if tbl.footnotes else None
        )

        mapped.append(
            MappedScheduleTable(
                schedule=tbl.schedule,
                legal_reference=tbl.legal_reference,
                title=tbl.title,
                pages=tuple(tbl.pages),
                source_lines=tuple(tbl.source_lines),
                unit_eur=tbl.unit_eur,
                is_empty_notice=tbl.is_empty_notice,
                empty_notice_text=tbl.empty_notice_text,
                check_status=tbl.check_status,
                check_notes=check_notes,
                footnotes_json=footnotes_json,
                rows=tuple(mapped_rows),
                sum_checks=tuple(mapped_checks),
            )
        )
    return tuple(mapped)


# --- Loaded (internal -> release) & Published dataclasses --------------------


@dataclass(frozen=True)
class LoadedScheduleAmount:
    """One loaded cell read from ``haushalt.schedule_amount``."""

    column_meaning: str
    basis: str | None
    basis_inferred: bool
    fiscal_year: int | None
    as_of_date: date | None
    maturity_year: int | None
    maturity_open_ended: bool
    amount: Decimal
    unit: str
    precision_eur: int | None
    footnote_marks: tuple[str, ...]
    page: int | None
    source_line: int | None


@dataclass(frozen=True)
class LoadedScheduleRow:
    """One loaded row read from ``haushalt.schedule_row``."""

    position: int
    row_key: str
    printed_label: str | None
    section: str | None
    is_total: bool
    page: int | None
    source_line: int | None
    amounts: tuple[LoadedScheduleAmount, ...]


@dataclass(frozen=True)
class LoadedScheduleCheck:
    """One loaded printed-sum check read from ``haushalt.schedule_sum_check``."""

    check_kind: str
    subject: str
    fiscal_year: int | None
    printed_value: Decimal
    computed_value: Decimal
    tolerance: Decimal
    status: str
    page: int | None
    source_line: int | None
    note: str | None


@dataclass(frozen=True)
class LoadedScheduleTable:
    """One loaded schedule table with document provenance for release reconciliation."""

    schedule: str
    legal_reference: str
    title: str
    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    pages: tuple[int, ...]
    source_lines: tuple[int, ...]
    unit_eur: int | None
    is_empty_notice: bool
    empty_notice_text: str | None
    check_status: str
    check_notes: str | None
    footnotes: Mapping[str, str]
    rows: tuple[LoadedScheduleRow, ...]
    sum_checks: tuple[LoadedScheduleCheck, ...]


@dataclass(frozen=True)
class PublishedScheduleTableRow:
    """One row of ``published.haushalt_schedule``."""

    position: int
    schedule: str
    legal_reference: str
    title: str
    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    pages: tuple[int, ...]
    source_lines: tuple[int, ...]
    unit_eur: int | None
    is_empty_notice: bool
    empty_notice_text: str | None
    check_status: str
    check_notes: str | None
    footnotes: Mapping[str, str]


@dataclass(frozen=True)
class PublishedScheduleRowMeta:
    """One row of ``published.haushalt_schedule_row``."""

    position: int
    schedule: str
    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    row_order: int
    row_key: str
    printed_label: str | None
    section: str | None
    is_total: bool
    page: int | None
    source_line: int | None


@dataclass(frozen=True)
class PublishedScheduleAmountRow:
    """One row of ``published.haushalt_schedule_amount``."""

    position: int
    schedule: str
    row_key: str
    printed_label: str | None
    section: str | None
    is_total: bool
    column_meaning: str
    basis: str | None
    basis_inferred: bool
    fiscal_year: int | None
    as_of_date: date | None
    maturity_year: int | None
    maturity_open_ended: bool
    amount: Decimal
    unit: str
    precision_eur: int | None
    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    page: int | None
    source_line: int | None
    selected: bool
    footnote: str | None


@dataclass(frozen=True)
class PublishedScheduleCheckRow:
    """One row of ``published.haushalt_schedule_check``."""

    position: int
    schedule: str
    check_kind: str
    subject: str
    fiscal_year: int | None
    as_of_date: date | None
    status: str
    expected_amount: Decimal | None
    observed_amount: Decimal | None
    diff_amount: Decimal | None
    tolerance: Decimal | None
    unit: str | None
    source_kind: str | None
    source_plan_year: int | None
    source_supplement: int | None
    document_sha256: str | None
    page: int | None
    source_line: int | None
    other_schedule: str | None
    other_document_sha256: str | None
    other_page: int | None
    note: str | None
    note_en: str | None
    observed_basis: str | None = None
    expected_basis: str | None = None


@dataclass(frozen=True)
class ReconciledSchedules:
    """All published schedule tables, rows, amounts, and proof checks for one release."""

    tables: tuple[PublishedScheduleTableRow, ...]
    rows: tuple[PublishedScheduleRowMeta, ...]
    amounts: tuple[PublishedScheduleAmountRow, ...]
    checks: tuple[PublishedScheduleCheckRow, ...]


# --- Reconciliation & Proof Checks ------------------------------------------

_SOURCE_KIND_PRIORITY: Mapping[str, int] = {
    "annual_accounts": 3,
    "supplementary_budget": 2,
    "budget_plan": 1,
}

_BASIS_PRIORITY: Mapping[str | None, int] = {
    "actual": 5,
    "supplement_new": 4,
    "plan": 3,
    "supplement_previous": 2,
    "supplement_change": 1,
    "unstated": 0,
    None: 0,
}

_PLAN_BASES: frozenset[str] = frozenset(
    {"plan", "supplement_previous", "supplement_change", "supplement_new"}
)

_UNSTATED_BASIS_NOTE_DE = (
    "Das Dokument gibt nicht an, ob es sich um einen Ist- oder Planwert handelt."
)
_UNSTATED_BASIS_NOTE_EN = (
    "The document does not state whether this figure is an actual or a plan value."
)


def _doc_label_de(source_kind: str, plan_year: int, supplement: int | None) -> str:
    if source_kind == "annual_accounts":
        return f"Jahresabschluss {plan_year}"
    if source_kind == "supplementary_budget" or supplement is not None:
        return f"{supplement or 1}. Nachtrag {plan_year}"
    return f"Haushaltsplan {plan_year}"


def _doc_label_en(source_kind: str, plan_year: int, supplement: int | None) -> str:
    if source_kind == "annual_accounts":
        return f"annual accounts {plan_year}"
    if source_kind == "supplementary_budget" or supplement is not None:
        return f"supplement {supplement or 1} ({plan_year})"
    return f"budget plan {plan_year}"


def _observation_rank(
    source_kind: str,
    source_plan_year: int,
    source_supplement: int | None,
    basis: str | None,
    basis_inferred: bool,
    precision_eur: int | None,
) -> tuple[int, int, int, int, int, int, int]:
    """Precedence: audited accounts > labelled over unstated > newest year > supplement new/plan over previous."""
    _ = basis_inferred
    is_accounts = 1 if source_kind == "annual_accounts" else 0
    is_labelled = 0 if basis in {None, "unstated"} else 1
    # A supplement's repeated pre-supplement column (supplement_previous) or delta column
    # (supplement_change) never outranks the original plan's own figure for that same year.
    is_supplement_authoritative = (
        1
        if (source_kind == "supplementary_budget" or source_supplement is not None)
        and basis not in {"supplement_previous", "supplement_change"}
        else 0
    )
    return (
        is_accounts,
        is_labelled,
        source_plan_year,
        is_supplement_authoritative,
        source_supplement or 0 if is_supplement_authoritative else 0,
        _BASIS_PRIORITY.get(basis, 0),
        -(precision_eur or 1),
    )


def _point_status(
    source_kind: str,
    basis: str | None,
    *,
    source_supplement: int | None = None,
) -> str:
    if source_kind == "annual_accounts":
        if basis == "plan":
            return "plan"
        if basis == "unstated":
            return "unstated"
        return "actual"
    if basis == "unstated":
        return "unstated"
    if basis == "actual":
        # Actual figures printed in a budget plan or supplement are preliminary until audited accounts exist
        return "preliminary"
    if basis == "supplement_previous":
        # Pre-supplement plan value repeated in a supplementary budget is still a plan figure, never an amended supplement total
        return "plan"
    if (
        source_kind == "supplementary_budget"
        or source_supplement is not None
        or basis
        in {
            "supplement_change",
            "supplement_new",
        }
    ):
        return "supplement"
    return "plan"


def _cross_stock_tolerance(p_obs: int | None, p_ref: int | None) -> Decimal:
    """Half-step combined rounding tolerance for comparing two printed monetary figures."""
    if (not p_obs or p_obs <= 1) and (not p_ref or p_ref <= 1):
        return Decimal("0.02")
    half_obs = Decimal(p_obs) / Decimal(2) if p_obs and p_obs > 1 else Decimal("0.50")
    half_ref = Decimal(p_ref) / Decimal(2) if p_ref and p_ref > 1 else Decimal("0.50")
    return half_obs + half_ref


def _resolve_footnote(marks: Sequence[str], footnotes: Mapping[str, str]) -> str | None:
    if not marks or not footnotes:
        return None
    parts = [
        f"{m}) {footnotes[m]}" if m.isdigit() else f"{m} {footnotes[m]}"
        for m in marks
        if m in footnotes
    ]
    return "; ".join(parts) if parts else None


def _is_audited_unit_scale_mismatch(
    *,
    obs_source_kind: str,
    obs_basis: str | None,
    obs_amount: Decimal,
    ref_source_kind: str,
    ref_basis: str | None,
    ref_amount: Decimal,
) -> bool:
    """Return True when two audited stock figures differ by ~1000x (suspected unit-scale mismatch)."""
    if (
        obs_source_kind != "annual_accounts"
        or ref_source_kind != "annual_accounts"
        or obs_basis != "actual"
        or ref_basis != "actual"
    ):
        return False
    a = abs(obs_amount)
    b = abs(ref_amount)
    if a == 0 or b == 0:
        return False
    hi = max(a, b)
    lo = min(a, b)
    if hi < Decimal("10000"):
        return False
    ratio = hi / lo
    return Decimal("900") <= ratio <= Decimal("1100")


def _cross_stock_status(
    diff: Decimal,
    tol: Decimal,
    observed_basis: str | None,
    expected_basis: str | None,
    *,
    is_plan_revision: bool = False,
    both_non_accounts: bool = False,
) -> str:
    """Classify a cross-document stock delta, separating plan-vs-actual, plan revisions, and unstated revisions."""
    if diff == 0:
        return "exact"
    if abs(diff) <= tol:
        return "rounding"
    if (observed_basis == "actual" and expected_basis in _PLAN_BASES) or (
        expected_basis == "actual" and observed_basis in _PLAN_BASES
    ):
        return "plan_vs_actual"
    if is_plan_revision and observed_basis in _PLAN_BASES and expected_basis in _PLAN_BASES:
        return "plan_revision"
    if is_plan_revision and both_non_accounts and "unstated" in (observed_basis, expected_basis):
        return "unstated_revision"
    return "diff"


def _stock_ref_rank(item: Mapping[str, Any]) -> tuple[int, int, int, int, int, int, int, int]:
    """Rank stock observations so audited closing/as-of stocks beat prior-year opening copies."""
    meaning_prio = 2 if item["column_meaning"] in {"closing_stock", "stock_at_date"} else 1
    base = _observation_rank(
        item["source_kind"],
        item["source_plan_year"],
        item["source_supplement"],
        item["basis"],
        item["basis_inferred"],
        item["precision_eur"],
    )
    return (base[0], meaning_prio, base[1], base[2], base[3], base[4], base[5], base[6])


def _role_index(
    profile: StateProfile,
) -> tuple[
    dict[str, set[tuple[str, str]]],
    dict[str, int],
    dict[str, tuple[str, ...]],
]:
    """Index ``(schedule_key, row_key)`` pairs by ``ScheduleRowSpec.semantic_role`` from ``profile``."""
    by_role: dict[str, set[tuple[str, str]]] = {}
    sched_prio: dict[str, int] = {}
    regime_tokens: dict[str, tuple[str, ...]] = {}
    for skey, form in profile.schedule_forms.items():
        if form.cross_schedule_priority:
            sched_prio[skey] = form.cross_schedule_priority
        if form.accounting_regime_footnote_tokens:
            regime_tokens[skey] = form.accounting_regime_footnote_tokens
        for row_spec in form.rows:
            if row_spec.semantic_role:
                by_role.setdefault(row_spec.semantic_role, set()).add((skey, row_spec.key))
    return by_role, sched_prio, regime_tokens


def reconcile_schedules(
    tables: Sequence[LoadedScheduleTable],
    *,
    profile: StateProfile,
    financial_statement_borrowing: Mapping[tuple[int, str], tuple[Decimal, str, int | None]]
    | None = None,
    financial_statement_redemption: Mapping[tuple[int, str], tuple[Decimal, str, int | None]]
    | None = None,
    financial_statement_borrowing_by_plan: Mapping[
        tuple[int, int, str], tuple[Decimal, str, int | None]
    ]
    | Mapping[tuple[int, int, int, str], tuple[Decimal, str, int | None]]
    | None = None,
    financial_statement_redemption_by_plan: Mapping[
        tuple[int, int, str], tuple[Decimal, str, int | None]
    ]
    | Mapping[tuple[int, int, int, str], tuple[Decimal, str, int | None]]
    | None = None,
    row_key_aliases: Mapping[str, Mapping[str, str]] | None = None,
) -> ReconciledSchedules:
    """Reconcile all loaded statutory schedules and produce every release-time proof check.

    Args:
        tables: Loaded schedule tables across all documents in the release.
        profile: Statutory state budget profile.
        financial_statement_borrowing: Mapping ``(fiscal_year, kind)`` where ``kind`` is
            ``"actual"`` or ``"plan"`` -> ``(amount_eur, document_sha256, page)`` for
            released overall financial statement borrowing (e.g. row 37).
        financial_statement_redemption: Same mapping for overall financial statement
            redemption (e.g. row 40).
    """
    ordered_tables = sorted(
        tables,
        key=lambda t: (
            t.schedule,
            t.source_plan_year,
            t.source_supplement or 0,
            _SOURCE_KIND_PRIORITY.get(t.source_kind, 0),
            t.document_sha256,
        ),
    )

    pub_tables: list[PublishedScheduleTableRow] = []
    pub_rows: list[PublishedScheduleRowMeta] = []
    raw_amounts: list[dict[str, Any]] = []
    raw_checks: list[dict[str, Any]] = []

    row_pos = 0
    for t_pos, tbl in enumerate(ordered_tables, start=1):
        pub_tables.append(
            PublishedScheduleTableRow(
                position=t_pos,
                schedule=tbl.schedule,
                legal_reference=tbl.legal_reference,
                title=tbl.title,
                source_kind=tbl.source_kind,
                source_plan_year=tbl.source_plan_year,
                source_supplement=tbl.source_supplement,
                document_sha256=tbl.document_sha256,
                pages=tbl.pages,
                source_lines=tbl.source_lines,
                unit_eur=tbl.unit_eur,
                is_empty_notice=tbl.is_empty_notice,
                empty_notice_text=tbl.empty_notice_text,
                check_status=tbl.check_status,
                check_notes=tbl.check_notes,
                footnotes=dict(tbl.footnotes),
            )
        )
        for row in tbl.rows:
            row_pos += 1
            resolved_rkey = _resolve_row_key_alias(
                tbl.schedule, row.row_key, row.printed_label, row_key_aliases
            )
            pub_rows.append(
                PublishedScheduleRowMeta(
                    position=row_pos,
                    schedule=tbl.schedule,
                    source_kind=tbl.source_kind,
                    source_plan_year=tbl.source_plan_year,
                    source_supplement=tbl.source_supplement,
                    document_sha256=tbl.document_sha256,
                    row_order=row.position,
                    row_key=resolved_rkey,
                    printed_label=row.printed_label,
                    section=row.section,
                    is_total=row.is_total,
                    page=row.page,
                    source_line=row.source_line,
                )
            )
            for amt in row.amounts:
                raw_amounts.append(
                    {
                        "schedule": tbl.schedule,
                        "row_key": resolved_rkey,
                        "printed_label": row.printed_label,
                        "section": row.section,
                        "is_total": row.is_total,
                        "column_meaning": amt.column_meaning,
                        "basis": amt.basis,
                        "basis_inferred": amt.basis_inferred,
                        "fiscal_year": amt.fiscal_year,
                        "as_of_date": amt.as_of_date,
                        "maturity_year": amt.maturity_year,
                        "maturity_open_ended": amt.maturity_open_ended,
                        "amount": amt.amount,
                        "unit": amt.unit,
                        "precision_eur": amt.precision_eur,
                        "source_kind": tbl.source_kind,
                        "source_plan_year": tbl.source_plan_year,
                        "source_supplement": tbl.source_supplement,
                        "document_sha256": tbl.document_sha256,
                        "page": amt.page,
                        "source_line": amt.source_line,
                        "footnote": _resolve_footnote(amt.footnote_marks, tbl.footnotes),
                    }
                )

        # 1. Printed sum checks from the reader
        for chk in tbl.sum_checks:
            diff = chk.printed_value - chk.computed_value
            note_de: str | None = chk.note
            note_en: str | None = chk.note
            if chk.status == "failed" and note_de is None:
                note_de = (
                    f"Gedruckter Wert ({_fmt_decimal(chk.printed_value)}) weicht von der "
                    f"nachgerechneten Summe ({_fmt_decimal(chk.computed_value)}) um "
                    f"{_fmt_decimal(diff)} ab."
                )
                note_en = (
                    f"Printed value ({_fmt_decimal(chk.printed_value)}) differs from "
                    f"recomputed sum ({_fmt_decimal(chk.computed_value)}) by "
                    f"{_fmt_decimal(diff)}."
                )
            raw_checks.append(
                {
                    "schedule": tbl.schedule,
                    "check_kind": "printed_sum",
                    "subject": f"{chk.check_kind}:{chk.subject}",
                    "fiscal_year": chk.fiscal_year,
                    "as_of_date": None,
                    "status": chk.status,
                    "expected_amount": chk.computed_value,
                    "observed_amount": chk.printed_value,
                    "diff_amount": diff,
                    "tolerance": chk.tolerance,
                    "unit": "EUR",
                    "source_kind": tbl.source_kind,
                    "source_plan_year": tbl.source_plan_year,
                    "source_supplement": tbl.source_supplement,
                    "document_sha256": tbl.document_sha256,
                    "page": chk.page,
                    "source_line": chk.source_line,
                    "other_schedule": None,
                    "other_document_sha256": None,
                    "other_page": None,
                    "note": note_de,
                    "note_en": note_en,
                }
            )

    # Select winning observation per series point within each schedule first
    # Key: (schedule, row_key, column_meaning, fiscal_year, as_of_date, maturity_year, maturity_open_ended)
    groups: dict[tuple[Any, ...], list[int]] = {}
    for idx, item in enumerate(raw_amounts):
        gkey = (
            item["schedule"],
            item["row_key"],
            item["column_meaning"],
            item["fiscal_year"],
            item["as_of_date"],
            item["maturity_year"],
            item["maturity_open_ended"],
        )
        groups.setdefault(gkey, []).append(idx)

    within_schedule_selected: set[int] = set()
    for _gkey, idxs in groups.items():
        winner_idx = max(
            idxs,
            key=lambda i: _observation_rank(
                raw_amounts[i]["source_kind"],
                raw_amounts[i]["source_plan_year"],
                raw_amounts[i]["source_supplement"],
                raw_amounts[i]["basis"],
                raw_amounts[i]["basis_inferred"],
                raw_amounts[i]["precision_eur"],
            ),
        )
        within_schedule_selected.add(winner_idx)

    # Finding 8: audited annual accounts win over plan/supplement figures sharing the same
    # semantic_role and balance date (marking superseded plan observations selected=False).
    by_role, sched_ref_prio, _regime_tokens = _role_index(profile)
    role_by_sched_row: dict[tuple[str, str], str] = {
        pair: role for role, pairs in by_role.items() for pair in pairs
    }
    audited_role_dates: set[tuple[str, date]] = set()
    for idx in within_schedule_selected:
        item = raw_amounts[idx]
        if (
            item["source_kind"] == "annual_accounts"
            and item["basis"] == "actual"
            and item["as_of_date"] is not None
            and item["column_meaning"] in {"closing_stock", "stock_at_date"}
        ):
            role = role_by_sched_row.get((item["schedule"], item["row_key"]))
            if role is not None:
                audited_role_dates.add((role, item["as_of_date"]))

    doc_dates_by_sched: dict[str, dict[tuple[Any, ...], set[date]]] = {}
    doc_row_dates_by_sched: dict[str, dict[tuple[tuple[Any, ...], str], set[date]]] = {}
    for item in raw_amounts:
        if item["as_of_date"] is None:
            continue
        dkey = (
            item["source_kind"],
            item["source_plan_year"],
            item["source_supplement"],
            item["document_sha256"],
        )
        doc_dates_by_sched.setdefault(item["schedule"], {}).setdefault(dkey, set()).add(
            item["as_of_date"]
        )
        doc_row_dates_by_sched.setdefault(item["schedule"], {}).setdefault(
            (dkey, item["row_key"]), set()
        ).add(item["as_of_date"])

    selected_indices: set[int] = set()
    for idx in within_schedule_selected:
        item = raw_amounts[idx]
        role = role_by_sched_row.get((item["schedule"], item["row_key"]))
        if (
            item["source_kind"] != "annual_accounts"
            and role is not None
            and item["as_of_date"] is not None
            and item["column_meaning"] in {"closing_stock", "stock_at_date"}
            and (role, item["as_of_date"]) in audited_role_dates
        ):
            continue
        # A newer document of the same schedule covering this balance date while leaving this row
        # blank/dashed withdraws the older non-audited forecast; audited accounts are never withdrawn.
        if item["source_kind"] != "annual_accounts" and item["as_of_date"] is not None:
            item_order = (item["source_plan_year"], item["source_supplement"] or 0)
            s_doc_dates = doc_dates_by_sched.get(item["schedule"], {})
            s_row_dates = doc_row_dates_by_sched.get(item["schedule"], {})
            withdrawn = any(
                (dkey[1], dkey[2] or 0) > item_order
                and item["as_of_date"] in ddates
                and item["as_of_date"] not in s_row_dates.get((dkey, item["row_key"]), set())
                for dkey, ddates in s_doc_dates.items()
            )
            if withdrawn:
                continue
        selected_indices.add(idx)

    # 2a. Same-schedule cross-document stock comparison across all stock columns sharing the
    # same balance date (including closing_stock of JA year N vs opening_stock of JA year N+1).
    stock_groups: dict[tuple[Any, ...], list[int]] = {}
    for idx, item in enumerate(raw_amounts):
        if (
            item["column_meaning"] in {"opening_stock", "closing_stock", "stock_at_date"}
            and item["unit"] == "EUR"
        ):
            if item["as_of_date"] is not None:
                skey: tuple[Any, ...] = (item["schedule"], item["row_key"], item["as_of_date"])
            else:
                skey = (
                    item["schedule"],
                    item["row_key"],
                    item["column_meaning"],
                    item["fiscal_year"],
                )
            stock_groups.setdefault(skey, []).append(idx)

    for _skey, idxs in stock_groups.items():
        if len(idxs) < 2:
            continue
        ref_idx = max(idxs, key=lambda i: _stock_ref_rank(raw_amounts[i]))
        ref = raw_amounts[ref_idx]
        for other_i in idxs:
            if other_i == ref_idx:
                continue
            obs = raw_amounts[other_i]
            if (
                obs["document_sha256"] == ref["document_sha256"]
                and obs["source_plan_year"] == ref["source_plan_year"]
                and obs["source_supplement"] == ref["source_supplement"]
            ):
                continue
            unit_mismatch = _is_audited_unit_scale_mismatch(
                obs_source_kind=obs["source_kind"],
                obs_basis=obs["basis"],
                obs_amount=obs["amount"],
                ref_source_kind=ref["source_kind"],
                ref_basis=ref["basis"],
                ref_amount=ref["amount"],
            )
            diff = obs["amount"] - ref["amount"]
            tol = _cross_stock_tolerance(obs["precision_eur"], ref["precision_eur"])
            is_rev = (obs["source_plan_year"], obs["source_supplement"] or 0) != (
                ref["source_plan_year"],
                ref["source_supplement"] or 0,
            )
            st = _cross_stock_status(
                diff,
                tol,
                obs["basis"],
                ref["basis"],
                is_plan_revision=is_rev,
                both_non_accounts=(
                    obs["source_kind"] != "annual_accounts"
                    and ref["source_kind"] != "annual_accounts"
                ),
            )
            ref_de = _doc_label_de(
                ref["source_kind"], ref["source_plan_year"], ref["source_supplement"]
            )
            ref_en = _doc_label_en(
                ref["source_kind"], ref["source_plan_year"], ref["source_supplement"]
            )
            if unit_mismatch:
                st = "diff"
                note_de: str | None = (
                    f"Möglicher Einheitenfehler (~1000-fache Abweichung zwischen zwei geprüften "
                    f"Jahresabschlüssen): {_fmt_decimal(obs['amount'])} EUR gegenüber "
                    f"{_fmt_decimal(ref['amount'])} EUR ({ref_de})."
                )
                note_en: str | None = (
                    f"Possible unit-scale mismatch (~1000x between two audited annual accounts): "
                    f"{_fmt_decimal(obs['amount'])} EUR vs. {_fmt_decimal(ref['amount'])} EUR ({ref_en})."
                )
            elif st == "plan_vs_actual":
                note_de: str | None = (
                    f"Planwert weicht um {_fmt_decimal(diff)} EUR vom Ist-Wert ({ref_de}) ab."
                )
                note_en: str | None = (
                    f"Planned stock differs by {_fmt_decimal(diff)} EUR from actual figure ({ref_en})."
                )
            elif st == "plan_revision":
                note_de = (
                    f"Planfortschreibung: Planwert weicht um {_fmt_decimal(diff)} EUR vom "
                    f"{ref_de} ab."
                )
                note_en = (
                    f"Plan revision: planned stock differs by {_fmt_decimal(diff)} EUR from "
                    f"{ref_en}."
                )
            elif st == "unstated_revision":
                note_de = (
                    f"Ungekennzeichnete Fortschreibung: Betrag ohne Basisangabe weicht um "
                    f"{_fmt_decimal(diff)} EUR vom {ref_de} ab."
                )
                note_en = (
                    f"Unlabelled revision: unstated-basis stock differs by {_fmt_decimal(diff)} EUR "
                    f"from {ref_en}."
                )
            elif st == "diff":
                note_de = f"Abweichung um {_fmt_decimal(diff)} EUR gegenüber {ref_de}."
                note_en = f"Differs by {_fmt_decimal(diff)} EUR from {ref_en}."
            else:
                note_de = None
                note_en = None
            raw_checks.append(
                {
                    "schedule": ref["schedule"],
                    "check_kind": "cross_document_stock",
                    "subject": (
                        f"{ref['row_key']}:{ref['as_of_date'] or ref['fiscal_year']}:"
                        f"{obs['source_plan_year']}_{obs['source_supplement'] or 0}"
                    ),
                    "fiscal_year": ref["fiscal_year"],
                    "as_of_date": ref["as_of_date"],
                    "status": st,
                    "expected_amount": ref["amount"],
                    "observed_amount": obs["amount"],
                    "diff_amount": diff,
                    "tolerance": tol,
                    "unit": "EUR",
                    "source_kind": obs["source_kind"],
                    "source_plan_year": obs["source_plan_year"],
                    "source_supplement": obs["source_supplement"],
                    "document_sha256": obs["document_sha256"],
                    "page": obs["page"],
                    "source_line": obs["source_line"],
                    "other_schedule": ref["schedule"],
                    "other_document_sha256": ref["document_sha256"],
                    "other_page": ref["page"],
                    "observed_basis": obs["basis"],
                    "expected_basis": ref["basis"],
                    "note": note_de,
                    "note_en": note_en,
                }
            )

    pub_amounts: list[PublishedScheduleAmountRow] = []
    for pos, item in enumerate(raw_amounts, start=1):
        pub_amounts.append(
            PublishedScheduleAmountRow(
                position=pos,
                schedule=item["schedule"],
                row_key=item["row_key"],
                printed_label=item["printed_label"],
                section=item["section"],
                is_total=item["is_total"],
                column_meaning=item["column_meaning"],
                basis=item["basis"],
                basis_inferred=item["basis_inferred"],
                fiscal_year=item["fiscal_year"],
                as_of_date=item["as_of_date"],
                maturity_year=item["maturity_year"],
                maturity_open_ended=item["maturity_open_ended"],
                amount=item["amount"],
                unit=item["unit"],
                precision_eur=item["precision_eur"],
                source_kind=item["source_kind"],
                source_plan_year=item["source_plan_year"],
                source_supplement=item["source_supplement"],
                document_sha256=item["document_sha256"],
                page=item["page"],
                source_line=item["source_line"],
                selected=(pos - 1) in selected_indices,
                footnote=item["footnote"],
            )
        )

    # Index per-schedule winning amounts for cross-schedule and financial-statement checks
    within_selected_rows = [
        a for idx_a, a in enumerate(pub_amounts) if idx_a in within_schedule_selected
    ]
    selected_rows = [a for a in pub_amounts if a.selected]
    core_loan_borrowing_keys = by_role.get("core_loan_borrowing", set())
    core_loan_redemption_keys = by_role.get("core_loan_redemption", set())
    memo_redemption_keys = by_role.get("memo_redemption_part", set())
    tp_opening_keys = by_role.get("third_party_opening", set())
    tp_closing_keys = by_role.get("third_party_closing", set())

    # 2b. Cross-schedule same-date stock comparison for every shared stock semantic_role
    # (core_loan_stock, cash_loans, credit_like_stock, total_liabilities, total_debt_primary, etc.).
    cross_role_candidates: dict[tuple[str, date], list[PublishedScheduleAmountRow]] = {}
    for a in within_selected_rows:
        if (
            a.as_of_date is None
            or a.unit != "EUR"
            or a.column_meaning not in {"closing_stock", "stock_at_date"}
        ):
            continue
        role = role_by_sched_row.get((a.schedule, a.row_key))
        if role is not None:
            cross_role_candidates.setdefault((role, a.as_of_date), []).append(a)

    seen_cross_sched_pairs: set[tuple[str, str, str, str, str, date]] = set()
    for (role, dt), cands in sorted(cross_role_candidates.items()):
        if len({c.schedule for c in cands}) < 2:
            continue
        ref = max(
            cands,
            key=lambda c: (
                1 if c.source_kind == "annual_accounts" else 0,
                sched_ref_prio.get(c.schedule, 0),
                _observation_rank(
                    c.source_kind,
                    c.source_plan_year,
                    c.source_supplement,
                    c.basis,
                    c.basis_inferred,
                    c.precision_eur,
                ),
            ),
        )
        ref_de = _doc_label_de(ref.source_kind, ref.source_plan_year, ref.source_supplement)
        ref_en = _doc_label_en(ref.source_kind, ref.source_plan_year, ref.source_supplement)
        for obs in cands:
            if obs is ref or obs.schedule == ref.schedule:
                continue
            seen_cross_sched_pairs.add(
                (obs.schedule, obs.document_sha256, ref.schedule, ref.document_sha256, role, dt)
            )
            unit_mismatch = _is_audited_unit_scale_mismatch(
                obs_source_kind=obs.source_kind,
                obs_basis=obs.basis,
                obs_amount=obs.amount,
                ref_source_kind=ref.source_kind,
                ref_basis=ref.basis,
                ref_amount=ref.amount,
            )
            diff = obs.amount - ref.amount
            tol = _cross_stock_tolerance(obs.precision_eur, ref.precision_eur)
            is_rev = (obs.source_plan_year, obs.source_supplement or 0) != (
                ref.source_plan_year,
                ref.source_supplement or 0,
            )
            st = _cross_stock_status(
                diff,
                tol,
                obs.basis,
                ref.basis,
                is_plan_revision=is_rev,
                both_non_accounts=(
                    obs.source_kind != "annual_accounts" and ref.source_kind != "annual_accounts"
                ),
            )
            if unit_mismatch:
                st = "diff"
                note_de = (
                    f"Möglicher Einheitenfehler (~1000-fache Abweichung zwischen zwei geprüften "
                    f"Jahresabschlüssen) für {role} zum {dt.isoformat()}: "
                    f"{_fmt_decimal(obs.amount)} EUR ({obs.schedule}) gegenüber "
                    f"{_fmt_decimal(ref.amount)} EUR ({ref.schedule}, {ref_de})."
                )
                note_en = (
                    f"Possible unit-scale mismatch (~1000x between two audited annual accounts) "
                    f"for {role} on {dt.isoformat()}: {_fmt_decimal(obs.amount)} EUR ({obs.schedule}) "
                    f"vs. {_fmt_decimal(ref.amount)} EUR ({ref.schedule}, {ref_en})."
                )
            elif st == "plan_vs_actual":
                note_de = (
                    f"Geplanter Bestand ({role}) zum {dt.isoformat()} in {obs.schedule} weicht "
                    f"um {_fmt_decimal(diff)} EUR vom Ist-Wert in {ref.schedule} ({ref_de}) ab."
                )
                note_en = (
                    f"Planned stock ({role}) on {dt.isoformat()} in {obs.schedule} differs "
                    f"by {_fmt_decimal(diff)} EUR from actual figure in {ref.schedule} ({ref_en})."
                )
            elif st == "plan_revision":
                note_de = (
                    f"Planfortschreibung: Bestand ({role}) zum {dt.isoformat()} in {obs.schedule} "
                    f"weicht um {_fmt_decimal(diff)} EUR von {ref.schedule} ({ref_de}) ab."
                )
                note_en = (
                    f"Plan revision: stock ({role}) on {dt.isoformat()} in {obs.schedule} differs "
                    f"by {_fmt_decimal(diff)} EUR from {ref.schedule} ({ref_en})."
                )
            elif st == "unstated_revision":
                note_de = (
                    f"Ungekennzeichnete Fortschreibung: Bestand ({role}) zum {dt.isoformat()} in "
                    f"{obs.schedule} weicht um {_fmt_decimal(diff)} EUR von {ref.schedule} ({ref_de}) ab."
                )
                note_en = (
                    f"Unlabelled revision: unstated-basis stock ({role}) on {dt.isoformat()} in "
                    f"{obs.schedule} differs by {_fmt_decimal(diff)} EUR from {ref.schedule} ({ref_en})."
                )
            elif st == "diff":
                note_de = (
                    f"Bestand ({role}) zum {dt.isoformat()} weicht zwischen {obs.schedule} und "
                    f"{ref.schedule} ({ref_de}) um {_fmt_decimal(diff)} EUR ab."
                )
                note_en = (
                    f"Stock ({role}) on {dt.isoformat()} differs between {obs.schedule} and "
                    f"{ref.schedule} ({ref_en}) by {_fmt_decimal(diff)} EUR."
                )
            else:
                note_de = None
                note_en = None
            raw_checks.append(
                {
                    "schedule": obs.schedule,
                    "check_kind": "cross_document_stock",
                    "subject": f"{role}:{dt.isoformat()}:vs_{ref.schedule}",
                    "fiscal_year": dt.year,
                    "as_of_date": dt,
                    "status": st,
                    "expected_amount": ref.amount,
                    "observed_amount": obs.amount,
                    "diff_amount": diff,
                    "tolerance": tol,
                    "unit": "EUR",
                    "source_kind": obs.source_kind,
                    "source_plan_year": obs.source_plan_year,
                    "source_supplement": obs.source_supplement,
                    "document_sha256": obs.document_sha256,
                    "page": obs.page,
                    "source_line": obs.source_line,
                    "other_schedule": ref.schedule,
                    "other_document_sha256": ref.document_sha256,
                    "other_page": ref.page,
                    "observed_basis": obs.basis,
                    "expected_basis": ref.basis,
                    "note": note_de,
                    "note_en": note_en,
                }
            )

    # 2c. Same-document cross-schedule stock comparisons (even for superseded plan years so
    # an internal misprint between two schedules in the same plan is still caught as `diff`).
    same_doc_role_cands: dict[tuple[str, str, date], list[PublishedScheduleAmountRow]] = {}
    for a in pub_amounts:
        if (
            a.as_of_date is None
            or a.unit != "EUR"
            or a.column_meaning not in {"closing_stock", "stock_at_date"}
        ):
            continue
        role = role_by_sched_row.get((a.schedule, a.row_key))
        if role is not None:
            same_doc_role_cands.setdefault((a.document_sha256, role, a.as_of_date), []).append(a)

    for (doc_sha, role, dt), cands in sorted(same_doc_role_cands.items()):
        if len({c.schedule for c in cands}) < 2:
            continue
        ref = max(
            cands,
            key=lambda c: (
                sched_ref_prio.get(c.schedule, 0),
                -(c.precision_eur or 1),
                c.schedule,
            ),
        )
        ref_de = _doc_label_de(ref.source_kind, ref.source_plan_year, ref.source_supplement)
        ref_en = _doc_label_en(ref.source_kind, ref.source_plan_year, ref.source_supplement)
        for obs in cands:
            if obs is ref or obs.schedule == ref.schedule:
                continue
            if (
                obs.schedule,
                doc_sha,
                ref.schedule,
                doc_sha,
                role,
                dt,
            ) in seen_cross_sched_pairs:
                continue
            seen_cross_sched_pairs.add((obs.schedule, doc_sha, ref.schedule, doc_sha, role, dt))
            diff = obs.amount - ref.amount
            tol = _cross_stock_tolerance(obs.precision_eur, ref.precision_eur)
            st = "exact" if diff == 0 else ("rounding" if abs(diff) <= tol else "diff")
            raw_checks.append(
                {
                    "schedule": obs.schedule,
                    "check_kind": "cross_document_stock",
                    "subject": (
                        f"{role}:{dt.isoformat()}:same_doc_"
                        f"{obs.source_plan_year}_{obs.source_supplement or 0}:vs_{ref.schedule}"
                    ),
                    "fiscal_year": dt.year,
                    "as_of_date": dt,
                    "status": st,
                    "expected_amount": ref.amount,
                    "observed_amount": obs.amount,
                    "diff_amount": diff,
                    "tolerance": tol,
                    "unit": "EUR",
                    "source_kind": obs.source_kind,
                    "source_plan_year": obs.source_plan_year,
                    "source_supplement": obs.source_supplement,
                    "document_sha256": obs.document_sha256,
                    "page": obs.page,
                    "source_line": obs.source_line,
                    "other_schedule": ref.schedule,
                    "other_document_sha256": ref.document_sha256,
                    "other_page": ref.page,
                    "observed_basis": obs.basis,
                    "expected_basis": ref.basis,
                    "note": (
                        f"Bestand ({role}) zum {dt.isoformat()} weicht innerhalb von {ref_de} "
                        f"zwischen {obs.schedule} und {ref.schedule} um {_fmt_decimal(diff)} EUR ab."
                        if st == "diff"
                        else None
                    ),
                    "note_en": (
                        f"Stock ({role}) on {dt.isoformat()} differs within {ref_en} between "
                        f"{obs.schedule} and {ref.schedule} by {_fmt_decimal(diff)} EUR."
                        if st == "diff"
                        else None
                    ),
                }
            )

    # 2d. Opening stock on 01.01.Y vs prior closing stock on 31.12.(Y-1) across non-third-party schedules
    opening_to_closing_row: dict[tuple[str, str], str] = {}
    for fkey, form in profile.schedule_forms.items():
        if any((fkey, r.key) in tp_opening_keys for r in form.rows):
            continue
        for rule in form.sum_rules:
            if (
                rule.check_kind == "rollforward"
                and rule.total_meaning == "closing_stock"
                and "opening_stock" in rule.add_meanings
                and rule.add_keys
                and rule.total_key
            ):
                opening_to_closing_row[(fkey, rule.add_keys[0])] = rule.total_key

    closing_by_sched_row_year: dict[tuple[str, str, int], PublishedScheduleAmountRow] = {}
    for a in within_selected_rows:
        if (
            a.column_meaning == "closing_stock"
            and a.unit == "EUR"
            and a.as_of_date is not None
            and a.as_of_date.month == 12
            and a.as_of_date.day == 31
            and (a.schedule, a.row_key) not in tp_closing_keys
        ):
            closing_by_sched_row_year[(a.schedule, a.row_key, a.as_of_date.year)] = a

    for obs in within_selected_rows:
        if (
            obs.column_meaning != "opening_stock"
            or obs.unit != "EUR"
            or obs.as_of_date is None
            or obs.as_of_date.month != 1
            or obs.as_of_date.day != 1
            or (obs.schedule, obs.row_key) in tp_opening_keys
        ):
            continue
        target_close_row = opening_to_closing_row.get((obs.schedule, obs.row_key), obs.row_key)
        prev_close = closing_by_sched_row_year.get(
            (obs.schedule, target_close_row, obs.as_of_date.year - 1)
        )
        if prev_close is None:
            continue
        diff = obs.amount - prev_close.amount
        tol = _cross_stock_tolerance(obs.precision_eur, prev_close.precision_eur)
        is_rev = (obs.source_plan_year, obs.source_supplement or 0) != (
            prev_close.source_plan_year,
            prev_close.source_supplement or 0,
        )
        st = _cross_stock_status(
            diff,
            tol,
            obs.basis,
            prev_close.basis,
            is_plan_revision=is_rev,
            both_non_accounts=(
                obs.source_kind != "annual_accounts" and prev_close.source_kind != "annual_accounts"
            ),
        )
        raw_checks.append(
            {
                "schedule": obs.schedule,
                "check_kind": "cross_document_stock",
                "subject": f"opening_vs_prior_closing:{obs.row_key}:{obs.as_of_date.isoformat()}",
                "fiscal_year": obs.as_of_date.year,
                "as_of_date": obs.as_of_date,
                "status": st,
                "expected_amount": prev_close.amount,
                "observed_amount": obs.amount,
                "diff_amount": diff,
                "tolerance": tol,
                "unit": "EUR",
                "source_kind": obs.source_kind,
                "source_plan_year": obs.source_plan_year,
                "source_supplement": obs.source_supplement,
                "document_sha256": obs.document_sha256,
                "page": obs.page,
                "source_line": obs.source_line,
                "other_schedule": prev_close.schedule,
                "other_document_sha256": prev_close.document_sha256,
                "other_page": prev_close.page,
                "observed_basis": obs.basis,
                "expected_basis": prev_close.basis,
                "note": (
                    f"Anfangsbestand am {obs.as_of_date.isoformat()} weicht um "
                    f"{_fmt_decimal(diff)} EUR vom Endbestand am "
                    f"{prev_close.as_of_date.isoformat()} ab."
                    if st not in {"exact", "rounding"} and prev_close.as_of_date is not None
                    else None
                ),
                "note_en": (
                    f"Opening stock on {obs.as_of_date.isoformat()} differs by "
                    f"{_fmt_decimal(diff)} EUR from closing stock on "
                    f"{prev_close.as_of_date.isoformat()}."
                    if st not in {"exact", "rounding"} and prev_close.as_of_date is not None
                    else None
                ),
            }
        )

    # 3 & 4. Compare borrowing & redemption against released financial statement
    # Both selected observations (against released overall financial statement) AND every plan's
    # own figure against that same plan's financial plan (even once accounts exist).
    def _normalize_by_plan_map(
        raw: Mapping[tuple[int, int, str], tuple[Decimal, str, int | None]]
        | Mapping[tuple[int, int, int, str], tuple[Decimal, str, int | None]]
        | None,
    ) -> dict[tuple[int, int, int, str], tuple[Decimal, str, int | None]]:
        out: dict[tuple[int, int, int, str], tuple[Decimal, str, int | None]] = {}
        if not raw:
            return out
        for k, v in raw.items():
            if len(k) == 4:
                out[k] = v
            else:
                out[(k[0], 0, k[1], k[2])] = v
        return out

    borr_map = dict(financial_statement_borrowing or {})
    red_map = dict(financial_statement_redemption or {})
    borr_by_plan = _normalize_by_plan_map(financial_statement_borrowing_by_plan)
    red_by_plan = _normalize_by_plan_map(financial_statement_redemption_by_plan)
    seen_fs_checks: set[tuple[str, str, int, str, int, int | None]] = set()

    def _emit_fs_flow_check(
        a: PublishedScheduleAmountRow,
        *,
        check_kind: str,
        subject: str,
        fs_kind: str,
        fs_amt: Decimal,
        fs_sha: str,
        fs_page: int | None,
    ) -> None:
        dedup = (
            a.schedule,
            check_kind,
            a.fiscal_year or 0,
            fs_kind,
            a.source_plan_year,
            a.source_supplement,
        )
        if dedup in seen_fs_checks:
            return
        seen_fs_checks.add(dedup)
        diff = a.amount - fs_amt
        tol = Decimal(a.precision_eur or 1)
        st = "exact" if diff == 0 else ("rounding" if abs(diff) <= tol else "diff")
        label_de = "Kreditaufnahme" if check_kind == "financial_statement_borrowing" else "Tilgung"
        label_en = "Borrowing" if check_kind == "financial_statement_borrowing" else "Redemption"
        raw_checks.append(
            {
                "schedule": a.schedule,
                "check_kind": check_kind,
                "subject": subject,
                "fiscal_year": a.fiscal_year,
                "as_of_date": None,
                "status": st,
                "expected_amount": fs_amt,
                "observed_amount": a.amount,
                "diff_amount": diff,
                "tolerance": tol,
                "unit": "EUR",
                "source_kind": a.source_kind,
                "source_plan_year": a.source_plan_year,
                "source_supplement": a.source_supplement,
                "document_sha256": a.document_sha256,
                "page": a.page,
                "source_line": a.source_line,
                "other_schedule": "financial_statement",
                "other_document_sha256": fs_sha,
                "other_page": fs_page,
                "observed_basis": a.basis,
                "expected_basis": fs_kind,
                "note": (
                    f"{label_de} {a.fiscal_year} ({fs_kind}) weicht um {_fmt_decimal(diff)} EUR "
                    "vom Finanzplan/-rechnung ab."
                    if st == "diff"
                    else None
                ),
                "note_en": (
                    f"{label_en} for {a.fiscal_year} ({fs_kind}) differs from the financial "
                    f"statement by {_fmt_decimal(diff)} EUR."
                    if st == "diff"
                    else None
                ),
            }
        )

    for a in selected_rows:
        if a.fiscal_year is None:
            continue
        fs_kind = "actual" if a.basis == "actual" else "plan"
        doc_key = (a.source_plan_year, a.source_supplement or 0, a.fiscal_year, fs_kind)
        if (a.schedule, a.row_key) in core_loan_borrowing_keys and a.column_meaning == "inflow":
            if fs_kind == "actual":
                fs_ref = borr_map.get((a.fiscal_year, "actual"))
            else:
                fs_ref = (
                    borr_by_plan.get(doc_key)
                    if borr_by_plan
                    else borr_map.get((a.fiscal_year, "plan"))
                )
            if fs_ref is not None:
                fs_amt, fs_sha, fs_page = fs_ref
                _emit_fs_flow_check(
                    a,
                    check_kind="financial_statement_borrowing",
                    subject=f"borrowing:{a.fiscal_year}:{fs_kind}",
                    fs_kind=fs_kind,
                    fs_amt=fs_amt,
                    fs_sha=fs_sha,
                    fs_page=fs_page,
                )
        elif (a.schedule, a.row_key) in core_loan_redemption_keys and a.column_meaning == "outflow":
            if fs_kind == "actual":
                fs_ref = red_map.get((a.fiscal_year, "actual"))
            else:
                fs_ref = (
                    red_by_plan.get(doc_key)
                    if red_by_plan
                    else red_map.get((a.fiscal_year, "plan"))
                )
            if fs_ref is not None:
                fs_amt, fs_sha, fs_page = fs_ref
                _emit_fs_flow_check(
                    a,
                    check_kind="financial_statement_redemption",
                    subject=f"redemption:{a.fiscal_year}:{fs_kind}",
                    fs_kind=fs_kind,
                    fs_amt=fs_amt,
                    fs_sha=fs_sha,
                    fs_page=fs_page,
                )

    # Also compare every plan's and supplement's own borrowing & redemption against that same
    # document's financial plan, even when a newer document or annual accounts superseded it.
    for a in pub_amounts:
        if a.fiscal_year is None or a.source_kind == "annual_accounts" or a.basis != "plan":
            continue
        plan_key = (a.source_plan_year, a.source_supplement or 0, a.fiscal_year, "plan")
        if (
            (a.schedule, a.row_key) in core_loan_borrowing_keys
            and a.column_meaning == "inflow"
            and plan_key in borr_by_plan
        ):
            fs_amt, fs_sha, fs_page = borr_by_plan[plan_key]
            _emit_fs_flow_check(
                a,
                check_kind="financial_statement_borrowing",
                subject=f"borrowing:{a.fiscal_year}:plan:{a.source_plan_year}_{a.source_supplement or 0}",
                fs_kind="plan",
                fs_amt=fs_amt,
                fs_sha=fs_sha,
                fs_page=fs_page,
            )
        elif (
            (a.schedule, a.row_key) in core_loan_redemption_keys
            and a.column_meaning == "outflow"
            and plan_key in red_by_plan
        ):
            fs_amt, fs_sha, fs_page = red_by_plan[plan_key]
            _emit_fs_flow_check(
                a,
                check_kind="financial_statement_redemption",
                subject=f"redemption:{a.fiscal_year}:plan:{a.source_plan_year}_{a.source_supplement or 0}",
                fs_kind="plan",
                fs_amt=fs_amt,
                fs_sha=fs_sha,
                fs_page=fs_page,
            )

    # Also compare cash-flow memo redemption split rows against the financial statement
    memo_redemptions: dict[tuple[str, int, str], list[PublishedScheduleAmountRow]] = {}
    for a in selected_rows:
        if (
            (a.schedule, a.row_key) in memo_redemption_keys
            and a.fiscal_year is not None
            and a.column_meaning == "outflow"
        ):
            fs_kind = "actual" if a.basis == "actual" else "plan"
            memo_redemptions.setdefault((a.schedule, a.fiscal_year, fs_kind), []).append(a)

    for (memo_sched, fy, fs_kind), parts in sorted(memo_redemptions.items()):
        lead = parts[0]
        memo_doc_key = (lead.source_plan_year, lead.source_supplement or 0, fy, fs_kind)
        fs_ref = red_by_plan.get(memo_doc_key) if red_by_plan else red_map.get((fy, fs_kind))
        if fs_ref is None and lead.source_supplement is None:
            fs_ref = red_map.get((fy, fs_kind))
        if fs_ref is None:
            continue
        fs_amt, fs_sha, fs_page = fs_ref
        total_memo = sum((p.amount for p in parts), Decimal(0))
        diff = total_memo - fs_amt
        tol = Decimal("1")
        st = "exact" if diff == 0 else ("rounding" if abs(diff) <= tol else "diff")
        raw_checks.append(
            {
                "schedule": memo_sched,
                "check_kind": "financial_statement_redemption",
                "subject": f"memo_redemption:{fy}:{fs_kind}",
                "fiscal_year": fy,
                "as_of_date": None,
                "status": st,
                "expected_amount": fs_amt,
                "observed_amount": total_memo,
                "diff_amount": diff,
                "tolerance": tol,
                "unit": "EUR",
                "source_kind": lead.source_kind,
                "source_plan_year": lead.source_plan_year,
                "source_supplement": lead.source_supplement,
                "document_sha256": lead.document_sha256,
                "page": lead.page,
                "source_line": lead.source_line,
                "other_schedule": "financial_statement",
                "other_document_sha256": fs_sha,
                "other_page": fs_page,
                "observed_basis": lead.basis,
                "expected_basis": fs_kind,
                "note": (
                    f"Summe der nachrichtlichen Tilgungszeilen {fy} ({fs_kind}) weicht um "
                    f"{_fmt_decimal(diff)} EUR von der Finanzrechnung/-plan ab."
                    if st == "diff"
                    else None
                ),
                "note_en": (
                    f"Sum of cash-flow memo redemption rows for {fy} ({fs_kind}) differs "
                    f"from the financial statement by {_fmt_decimal(diff)} EUR."
                    if st == "diff"
                    else None
                ),
            }
        )

    # 5. Third-party funds opening(year) vs closing(year - 1) roll-forward check (NEVER bridge!)
    tp_open: dict[tuple[str, int], PublishedScheduleAmountRow] = {}
    tp_close: dict[tuple[str, int], PublishedScheduleAmountRow] = {}
    for a in selected_rows:
        if a.fiscal_year is None:
            continue
        if (a.schedule, a.row_key) in tp_opening_keys:
            tp_open[(a.schedule, a.fiscal_year)] = a
        elif (a.schedule, a.row_key) in tp_closing_keys:
            tp_close[(a.schedule, a.fiscal_year)] = a

    for tp_sched, yr in sorted(tp_open):
        prev = tp_close.get((tp_sched, yr - 1))
        if prev is None:
            continue
        cur = tp_open[(tp_sched, yr)]
        diff = cur.amount - prev.amount
        tol = Decimal("0.02")
        if diff == 0:
            st = "exact"
            note_de = None
            note_en = None
        elif abs(diff) <= tol:
            st = "rounding"
            note_de = None
            note_en = None
        else:
            st = "break"
            note_de = (
                f"Anfangsbestand {yr} ({_fmt_decimal(cur.amount)} EUR) entspricht nicht dem "
                f"Endbestand {yr - 1} ({_fmt_decimal(prev.amount)} EUR); Differenz "
                f"{_fmt_decimal(diff)} EUR (nicht überbrückt)."
            )
            note_en = (
                f"Opening balance for {yr} ({_fmt_decimal(cur.amount)} EUR) does not equal "
                f"closing balance for {yr - 1} ({_fmt_decimal(prev.amount)} EUR); difference "
                f"{_fmt_decimal(diff)} EUR (not bridged)."
            )
        raw_checks.append(
            {
                "schedule": tp_sched,
                "check_kind": "third_party_rollforward",
                "subject": f"opening_{yr}_vs_closing_{yr - 1}",
                "fiscal_year": yr,
                "as_of_date": date(yr, 1, 1),
                "status": st,
                "expected_amount": prev.amount,
                "observed_amount": cur.amount,
                "diff_amount": diff,
                "tolerance": tol,
                "unit": "EUR",
                "source_kind": cur.source_kind,
                "source_plan_year": cur.source_plan_year,
                "source_supplement": cur.source_supplement,
                "document_sha256": cur.document_sha256,
                "page": cur.page,
                "source_line": cur.source_line,
                "other_schedule": tp_sched,
                "other_document_sha256": prev.document_sha256,
                "other_page": prev.page,
                "observed_basis": cur.basis,
                "expected_basis": prev.basis,
                "note": note_de,
                "note_en": note_en,
            }
        )

    # 6. Sentinel release summary row proving schedule checks ran for this release
    summary_status = "ok" if pub_tables else "empty"
    n_failed = sum(1 for c in raw_checks if c["status"] == "failed")
    n_diff = sum(1 for c in raw_checks if c["status"] == "diff")
    n_break = sum(1 for c in raw_checks if c["status"] == "break")
    finding_parts_de: list[str] = []
    finding_parts_en: list[str] = []
    if n_failed:
        finding_parts_de.append(f"{n_failed} Summenfehler")
        finding_parts_en.append(f"{n_failed} failed sum(s)")
    if n_diff:
        finding_parts_de.append(f"{n_diff} Abweichungen")
        finding_parts_en.append(f"{n_diff} difference(s)")
    if n_break:
        finding_parts_de.append(f"{n_break} Eröffnungsbrüche")
        finding_parts_en.append(f"{n_break} opening-balance break(s)")
    detail_de = f" ({', '.join(finding_parts_de)})" if finding_parts_de else ""
    detail_en = f" ({', '.join(finding_parts_en)})" if finding_parts_en else ""
    raw_checks.append(
        {
            "schedule": "release",
            "check_kind": "release_summary",
            "subject": "release",
            "fiscal_year": None,
            "as_of_date": None,
            "status": summary_status,
            "expected_amount": None,
            "observed_amount": None,
            "diff_amount": None,
            "tolerance": None,
            "unit": None,
            "source_kind": None,
            "source_plan_year": None,
            "source_supplement": None,
            "document_sha256": None,
            "page": None,
            "source_line": None,
            "other_schedule": None,
            "other_document_sha256": None,
            "other_page": None,
            "note": (
                f"{len(pub_tables)} gesetzliche Übersichten geprüft{detail_de}."
                if pub_tables
                else "Keine gesetzlichen Übersichten in diesem Release enthalten."
            ),
            "note_en": (
                f"{len(pub_tables)} statutory schedule tables checked{detail_en}."
                if pub_tables
                else "No statutory schedule tables present in this release."
            ),
        }
    )

    pub_checks: list[PublishedScheduleCheckRow] = [
        PublishedScheduleCheckRow(position=idx, **chk)
        for idx, chk in enumerate(raw_checks, start=1)
    ]

    return ReconciledSchedules(
        tables=tuple(pub_tables),
        rows=tuple(pub_rows),
        amounts=tuple(pub_amounts),
        checks=tuple(pub_checks),
    )


# --- Debt per resident (using platform GET /v1/population/{ars}) ------------


def _find_prior_year_end_population(
    figures: Sequence[Mapping[str, Any]],
    fiscal_year: int,
) -> tuple[Mapping[str, Any], bool] | None:
    """Return ``(figure, is_fallback_date)`` for 31 Dec of ``fiscal_year - 1`` or nearest prior."""
    target = f"{fiscal_year - 1}-12-31"
    for fig in figures:
        if fig.get("reference_date") == target:
            return fig, False
    # Fallback: latest reference date on or before target
    candidates = [
        fig
        for fig in figures
        if isinstance(fig.get("reference_date"), str) and fig["reference_date"] <= target
    ]
    if not candidates:
        return None
    best = max(candidates, key=lambda f: str(f["reference_date"]))
    return best, True


def compute_debt_per_resident(
    schedules_payload: Sequence[Mapping[str, Any]],
    *,
    ars: str,
    population: Mapping[str, Any] | None,
    profile: StateProfile | None = None,
) -> dict[str, Any]:
    """Build the ``debt_per_resident`` section using the platform's ``GET /v1/population/{ars}`` answer."""
    endpoint = f"/v1/population/{ars}"
    if population is None or not population.get("figures"):
        has_schedules = bool(schedules_payload)
        return {
            "population_dataset": "bevoelkerung",
            "population_endpoint": endpoint,
            "population_release": None,
            "denominator_rule": "prior_year_end",
            "finanzstatistik_difference": FINANZSTATISTIK_DIFFERENCE_SENTENCE,
            "note": (
                "Kein freigegebener Bevölkerungsstand zum Freeze-Zeitpunkt verfügbar; "
                "Pro-Kopf-Verschuldung konnte nicht berechnet werden."
                if has_schedules
                else None
            ),
            "note_en": (
                "No released population figure was available at freeze time; "
                "debt per resident could not be calculated."
                if has_schedules
                else None
            ),
            "series": [],
        }

    pop_release = population.get("release")
    figures = list(population.get("figures") or ())

    by_role, sched_prio, _ = _role_index(profile) if profile is not None else ({}, {}, {})
    core_loan_keys = by_role.get("core_loan_stock", set())
    total_debt_keys = by_role.get("total_debt_primary", set())
    printed_loans_keys = by_role.get("printed_per_resident_loans", set())
    printed_total_keys = by_role.get("printed_per_resident_total_debt", set())

    # Index printed per-resident figures and primary debt stocks using state-profile semantic roles
    printed_loans_per_res: dict[int, str] = {}
    printed_nr17_per_res: dict[int, str] = {}
    loans_by_year: dict[int, tuple[Mapping[str, Any], str]] = {}
    nr17_by_year: dict[int, tuple[Mapping[str, Any], str]] = {}

    for sched in schedules_payload:
        skey = sched["key"]
        for ser in sched.get("series") or ():
            rkey = ser["row_key"]
            cmean = ser["column_meaning"]
            pair = (skey, rkey)
            for pt in ser.get("points") or ():
                if pt.get("status") == "withdrawn" or pt.get("amount") is None:
                    continue
                fy = pt.get("fiscal_year")
                if not isinstance(fy, int):
                    continue
                actual_sched = str(pt.get("source_schedule") or skey)
                if pair in printed_loans_keys:
                    printed_loans_per_res[fy] = pt["amount"]
                elif pair in printed_total_keys:
                    printed_nr17_per_res[fy] = pt["amount"]
                elif pair in core_loan_keys and cmean in {"closing_stock", "stock_at_date"}:
                    prev_entry = loans_by_year.get(fy)
                    cur_rank = (
                        1 if pt.get("status") == "actual" else 0,
                        sched_prio.get(actual_sched, 0),
                    )
                    if prev_entry is None or cur_rank > (
                        1 if prev_entry[0].get("status") == "actual" else 0,
                        sched_prio.get(prev_entry[1], 0),
                    ):
                        loans_by_year[fy] = (pt, actual_sched)
                elif pair in total_debt_keys and cmean == "stock_at_date":
                    nr17_by_year[fy] = (pt, actual_sched)

    skipped_years: set[int] = set()

    def _build_scope_points(
        by_year: Mapping[int, tuple[Mapping[str, Any], str]],
        printed_map: Mapping[int, str],
    ) -> list[dict[str, Any]]:
        pts: list[dict[str, Any]] = []
        for fy in sorted(by_year):
            pt, skey = by_year[fy]
            debt_eur = pt.get("amount_eur")
            if debt_eur is None:
                continue
            pop_match = _find_prior_year_end_population(figures, fy)
            if pop_match is None:
                skipped_years.add(fy)
                continue
            fig, is_fallback = pop_match
            residents = int(fig["residents"])
            if residents <= 0:
                skipped_years.add(fy)
                continue
            exact = (Decimal(debt_eur) / Decimal(residents)).quantize(Decimal("0.01"))
            rounded = int((Decimal(debt_eur) / Decimal(residents)).quantize(Decimal("1")))
            pts.append(
                {
                    "fiscal_year": fy,
                    "as_of_date": pt.get("as_of_date") or f"{fy}-12-31",
                    "status": pt["status"],
                    "debt_eur": debt_eur,
                    "residents": residents,
                    "population_reference_date": str(fig["reference_date"]),
                    "population_basis": fig.get("basis"),
                    "population_is_fallback_date": is_fallback,
                    "debt_per_resident_eur": rounded,
                    "debt_per_resident_exact": f"{exact:.2f}",
                    "printed_per_resident_eur": printed_map.get(fy),
                    "schedule": skey,
                    "document_sha256": pt["document_sha256"],
                    "page": pt.get("page"),
                    "population_official_url": str(fig["official_url"]),
                    "population_sha256": str(fig["sha256"]),
                }
            )
        return pts

    series_out: list[dict[str, Any]] = []
    loans_pts = _build_scope_points(loans_by_year, printed_loans_per_res)
    if loans_pts:
        series_out.append(
            {
                "key": "investment_loans",
                "label_de": "Investitionskredite Kernhaushalt je Einwohnerin und Einwohner",
                "label_en": "Core-budget investment loans per resident",
                "points": loans_pts,
            }
        )
    nr17_pts = _build_scope_points(nr17_by_year, printed_nr17_per_res)
    if nr17_pts:
        series_out.append(
            {
                "key": "total_debt_i",
                "label_de": "Gesamtverschuldung I je Einwohnerin und Einwohner",
                "label_en": "Total municipal debt I per resident",
                "points": nr17_pts,
            }
        )

    pop_release_out: dict[str, Any] | None = None
    if isinstance(pop_release, Mapping):
        pop_release_out = {
            "label": str(pop_release["label"]),
            "released_at": str(pop_release["released_at"]),
            "licence": str(pop_release["licence"]),
        }

    note_de: str | None = None
    note_en: str | None = None
    if skipped_years:
        yrs_str = ", ".join(str(y) for y in sorted(skipped_years))
        note_de = (
            f"Für {yrs_str} liegt kein passender Bevölkerungsstand (Stichtag 31.12. des "
            "Vorjahres) vor; diese Jahre fehlen in der Pro-Kopf-Reihe."
        )
        note_en = (
            f"No prior-year-end population figure was available for {yrs_str}; "
            "these years are omitted from the per-resident series."
        )

    return {
        "population_dataset": "bevoelkerung",
        "population_endpoint": endpoint,
        "population_release": pop_release_out,
        "denominator_rule": "prior_year_end",
        "finanzstatistik_difference": FINANZSTATISTIK_DIFFERENCE_SENTENCE,
        "note": note_de,
        "note_en": note_en,
        "series": series_out,
    }


# --- Read-API Answer Builder (`GET /v1/budget/{ars}/schedules`) --------------


def build_schedules_answer(
    data: Any,
    ars: str,
    *,
    require_stored_checks: bool = False,
    population: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the ``GET /v1/budget/{ars}/schedules`` read-API answer from ``PublishedRelease``."""
    from haushalt.answers import ProblemError, _area_dict, _release_dict, _require_area

    _require_area(data, ars)
    has_release_summary = any(c.check_kind == "release_summary" for c in data.schedule_checks)
    if require_stored_checks and not has_release_summary:
        raise ProblemError(
            code="missing_schedule_check",
            title="Schedule checks missing",
            detail=SCHEDULE_CHECK_REFREEZE_HINT,
            status=500,
        )

    area_dict = _area_dict(data.release)
    release_dict = _release_dict(data.release)
    by_role, sched_prio, regime_tokens = _role_index(data.profile)
    tp_opening_keys = by_role.get("third_party_opening", set())
    role_by_sched_row: dict[tuple[str, str], str] = {
        pair: role for role, pairs in by_role.items() for pair in pairs
    }

    # Index winning audited annual-accounts stock rows by (semantic_role, as_of_date) so
    # plan-only schedule series (e.g. loans_nr2.loans_closing) surface the audited figure
    # as the point and keep the superseded plan observation in `others` (Finding 8).
    audited_winner_by_role_date: dict[tuple[str, date], PublishedScheduleAmountRow] = {}
    for amt in data.schedule_amounts:
        if (
            not amt.selected
            or amt.source_kind != "annual_accounts"
            or amt.basis != "actual"
            or amt.as_of_date is None
            or amt.column_meaning not in {"closing_stock", "stock_at_date"}
        ):
            continue
        role = role_by_sched_row.get((amt.schedule, amt.row_key))
        if role is None:
            continue
        rkey_dt = (role, amt.as_of_date)
        prev = audited_winner_by_role_date.get(rkey_dt)
        if prev is None or sched_prio.get(amt.schedule, 0) > sched_prio.get(prev.schedule, 0):
            audited_winner_by_role_date[rkey_dt] = amt

    # Index third-party rollforward breaks by (schedule, fiscal_year) so series points carry explicit breaks
    tp_breaks_by_year: dict[tuple[str, int], PublishedScheduleCheckRow] = {
        (chk.schedule, chk.fiscal_year): chk
        for chk in data.schedule_checks
        if chk.check_kind == "third_party_rollforward"
        and chk.status == "break"
        and chk.fiscal_year is not None
    }

    # Group schedule tables and amounts by schedule key
    tables_by_sched: dict[str, list[PublishedScheduleTableRow]] = {}
    for tbl in data.schedule_tables:
        tables_by_sched.setdefault(tbl.schedule, []).append(tbl)

    amounts_by_sched: dict[str, list[PublishedScheduleAmountRow]] = {}
    for amt in data.schedule_amounts:
        amounts_by_sched.setdefault(amt.schedule, []).append(amt)

    schedules_out: list[dict[str, Any]] = []
    for skey in sorted(tables_by_sched):
        stables = sorted(
            tables_by_sched[skey],
            key=lambda t: (t.source_plan_year, t.source_supplement or 0, t.document_sha256),
        )
        lead_tbl = stables[-1]
        table_summaries = [
            {
                "source_kind": t.source_kind,
                "source_plan_year": t.source_plan_year,
                "supplement": t.source_supplement,
                "document_sha256": t.document_sha256,
                "pages": list(t.pages),
                "source_lines": list(t.source_lines),
                "unit_eur": t.unit_eur,
                "is_empty_notice": t.is_empty_notice,
                "empty_notice_text": t.empty_notice_text,
                "check_status": t.check_status,
                "check_notes": t.check_notes,
                "footnotes": dict(t.footnotes),
            }
            for t in stables
        ]

        # Build per-document date coverage, row footnotes, and sum-rule component index
        sched_form = data.profile.schedule_forms.get(skey)
        table_by_doc_key = {
            (t.source_kind, t.source_plan_year, t.source_supplement, t.document_sha256): t
            for t in stables
        }
        doc_dates: dict[tuple[Any, ...], set[date]] = {}
        doc_row_dates: dict[tuple[tuple[Any, ...], str], set[date]] = {}
        row_known_footnotes: dict[str, set[str]] = {}
        doc_row_footnotes: dict[tuple[tuple[Any, ...], str], list[str]] = {}
        for amt in amounts_by_sched.get(skey, ()):
            dkey = (
                amt.source_kind,
                amt.source_plan_year,
                amt.source_supplement,
                amt.document_sha256,
            )
            if amt.as_of_date is not None:
                doc_dates.setdefault(dkey, set()).add(amt.as_of_date)
                doc_row_dates.setdefault((dkey, amt.row_key), set()).add(amt.as_of_date)
            if amt.footnote:
                row_known_footnotes.setdefault(amt.row_key, set()).add(amt.footnote)
                fn_list = doc_row_footnotes.setdefault((dkey, amt.row_key), [])
                if amt.footnote not in fn_list:
                    fn_list.append(amt.footnote)

        sum_addends_by_total: dict[str, tuple[str, ...]] = {}
        row_label_de_by_key: dict[str, str] = {}
        row_label_en_by_key: dict[str, str] = {}
        fixed_form_row_keys: set[str] = set()
        if sched_form is not None:
            for rs in sched_form.rows:
                fixed_form_row_keys.add(rs.key)
                row_label_de_by_key[rs.key] = rs.label_de or rs.key
                row_label_en_by_key[rs.key] = rs.label_en or rs.key
            for rule in sched_form.sum_rules:
                if rule.add_keys:
                    prev_keys = sum_addends_by_total.get(rule.total_key, ())
                    merged_keys = tuple(dict.fromkeys((*prev_keys, *rule.add_keys)))
                    sum_addends_by_total[rule.total_key] = merged_keys

        # Build series grouped by (row_key, column_meaning)
        by_series_key: dict[tuple[str, str], list[PublishedScheduleAmountRow]] = {}
        supp_new_keys: set[tuple[str, int, int | None, int | None, bool, int | None]] = set()
        for amt in amounts_by_sched.get(skey, ()):
            by_series_key.setdefault((amt.row_key, amt.column_meaning), []).append(amt)
            if amt.column_meaning == "maturity_year" and amt.basis == "supplement_new":
                supp_new_keys.add(
                    (
                        amt.row_key,
                        amt.source_plan_year,
                        amt.fiscal_year,
                        amt.maturity_year,
                        amt.maturity_open_ended,
                        amt.source_supplement,
                    )
                )

        # Record non-zero supplement delta observations whose document prints no new total, so
        # the pre-supplement plan point carries a plain bilingual note pointing to the change series.
        unapplied_supp_changes: dict[
            tuple[str, int, int | None, int | None, bool], PublishedScheduleAmountRow
        ] = {}
        for amt in amounts_by_sched.get(skey, ()):
            if (
                amt.column_meaning == "change"
                and amt.basis == "supplement_change"
                and amt.amount != 0
            ):
                new_key = (
                    amt.row_key,
                    amt.source_plan_year,
                    amt.fiscal_year,
                    amt.maturity_year,
                    amt.maturity_open_ended,
                    amt.source_supplement,
                )
                if new_key not in supp_new_keys:
                    ck = (
                        amt.row_key,
                        amt.source_plan_year,
                        amt.fiscal_year,
                        amt.maturity_year,
                        amt.maturity_open_ended,
                    )
                    prev = unapplied_supp_changes.get(ck)
                    if prev is None or (amt.source_supplement or 0) >= (
                        prev.source_supplement or 0
                    ):
                        unapplied_supp_changes[ck] = amt

        series_list: list[dict[str, Any]] = []
        for (rkey, cmean), obs_list in sorted(by_series_key.items()):
            # Group by chronological point key
            by_point: dict[tuple[Any, ...], list[PublishedScheduleAmountRow]] = {}
            for o in obs_list:
                pkey = (o.fiscal_year, o.as_of_date, o.maturity_year, o.maturity_open_ended)
                by_point.setdefault(pkey, []).append(o)

            sorted_pkeys = sorted(
                by_point,
                key=lambda k: (
                    k[0] if k[0] is not None else -1,
                    k[1].isoformat() if k[1] is not None else "",
                    k[2] if k[2] is not None else -1,
                    1 if k[3] else 0,
                ),
            )
            points_out: list[dict[str, Any]] = []
            breaks_out: list[dict[str, Any]] = []
            seen_breaks: set[tuple[int | None, str]] = set()
            lead_obs = obs_list[-1]
            prev_dynamic_label: str | None = None

            for pkey in sorted_pkeys:
                group = by_point[pkey]
                local_winner = next((o for o in group if o.selected), None)
                as_of_dt = pkey[1]
                if local_winner is not None:
                    winner: PublishedScheduleAmountRow | None = local_winner
                    lead_obs = local_winner
                else:
                    # Point in this schedule was superseded by an audited annual-accounts figure
                    # sharing the same semantic_role and balance date, OR withdrawn by a newer doc.
                    lead_obs = group[0]
                    role = role_by_sched_row.get((skey, rkey))
                    audited = (
                        audited_winner_by_role_date.get((role, as_of_dt))
                        if role is not None
                        and as_of_dt is not None
                        and cmean in {"closing_stock", "stock_at_date"}
                        else None
                    )
                    if audited is not None:
                        winner = audited
                    elif as_of_dt is not None and all(
                        o.source_kind != "annual_accounts" for o in group
                    ):
                        newest_obs_order = max(
                            (o.source_plan_year, o.source_supplement or 0) for o in group
                        )
                        wd_tables = [
                            t
                            for t in stables
                            if (t.source_plan_year, t.source_supplement or 0) > newest_obs_order
                            and as_of_dt
                            in doc_dates.get(
                                (
                                    t.source_kind,
                                    t.source_plan_year,
                                    t.source_supplement,
                                    t.document_sha256,
                                ),
                                set(),
                            )
                            and as_of_dt
                            not in doc_row_dates.get(
                                (
                                    (
                                        t.source_kind,
                                        t.source_plan_year,
                                        t.source_supplement,
                                        t.document_sha256,
                                    ),
                                    rkey,
                                ),
                                set(),
                            )
                        ]
                        if wd_tables:
                            wd = wd_tables[-1]
                            wd_footnote: str | None = None
                            known_fns = row_known_footnotes.get(rkey, set())
                            for wt in reversed(wd_tables):
                                wt_key = (
                                    wt.source_kind,
                                    wt.source_plan_year,
                                    wt.source_supplement,
                                    wt.document_sha256,
                                )
                                direct_fns = doc_row_footnotes.get((wt_key, rkey))
                                if direct_fns:
                                    wd_footnote = direct_fns[0]
                                    break
                                if known_fns:
                                    matched_fn = next(
                                        (
                                            text
                                            for text in wt.footnotes.values()
                                            if text in known_fns
                                            or any(text in kf for kf in known_fns)
                                        ),
                                        None,
                                    )
                                    if matched_fn is not None:
                                        wd_footnote = matched_fn
                                        break
                            wd_de = _doc_label_de(
                                wd.source_kind, wd.source_plan_year, wd.source_supplement
                            )
                            wd_en = _doc_label_en(
                                wd.source_kind, wd.source_plan_year, wd.source_supplement
                            )
                            note_de = (
                                f"{wd_de} weist für diesen Stichtag keinen Betrag mehr aus: "
                                f"{wd_footnote}"
                                if wd_footnote
                                else f"{wd_de} weist für diesen Stichtag keinen Betrag mehr aus."
                            )
                            note_en = (
                                f"{wd_en} no longer prints an amount for this date: {wd_footnote}"
                                if wd_footnote
                                else f"{wd_en} no longer prints an amount for this date."
                            )
                            wd_mark = {
                                "kind": "withdrawn_forecast",
                                "note": note_de,
                                "note_en": note_en,
                            }
                            wd_fy = pkey[0] if pkey[0] is not None else as_of_dt.year
                            bkey = (wd_fy, "withdrawn_forecast")
                            if bkey not in seen_breaks:
                                seen_breaks.add(bkey)
                                breaks_out.append(
                                    {
                                        "fiscal_year": wd_fy,
                                        "kind": "withdrawn_forecast",
                                        "note": note_de,
                                        "note_en": note_en,
                                    }
                                )
                            wd_others = [
                                {
                                    "status": _point_status(
                                        o.source_kind,
                                        o.basis,
                                        source_supplement=o.source_supplement,
                                    ),
                                    "basis": o.basis,
                                    "basis_inferred": o.basis_inferred,
                                    "amount": _fmt_decimal(o.amount) or "0",
                                    "amount_eur": _int_eur(o.amount, o.unit),
                                    "precision_eur": o.precision_eur,
                                    "source_schedule": o.schedule,
                                    "source_kind": o.source_kind,
                                    "source_plan_year": o.source_plan_year,
                                    "supplement": o.source_supplement,
                                    "document_sha256": o.document_sha256,
                                    "page": o.page,
                                    "source_line": o.source_line,
                                    "footnote": o.footnote,
                                }
                                for o in group
                            ]
                            points_out.append(
                                {
                                    "fiscal_year": wd_fy,
                                    "as_of_date": as_of_dt.isoformat(),
                                    "maturity_year": pkey[2],
                                    "maturity_open_ended": bool(pkey[3]),
                                    "status": "withdrawn",
                                    "basis": None,
                                    "basis_inferred": False,
                                    "basis_note": None,
                                    "basis_note_en": None,
                                    "amount": None,
                                    "amount_eur": None,
                                    "precision_eur": None,
                                    "source_schedule": skey,
                                    "source_kind": wd.source_kind,
                                    "source_plan_year": wd.source_plan_year,
                                    "supplement": wd.source_supplement,
                                    "document_sha256": wd.document_sha256,
                                    "page": wd.pages[0] if wd.pages else None,
                                    "source_line": wd.source_lines[0] if wd.source_lines else None,
                                    "footnote": wd_footnote,
                                    "others": wd_others,
                                    "definition_change": wd_mark,
                                }
                            )
                            continue
                        winner = group[0]
                    else:
                        winner = group[0]
                assert winner is not None
                others = [
                    {
                        "status": _point_status(
                            o.source_kind, o.basis, source_supplement=o.source_supplement
                        ),
                        "basis": o.basis,
                        "basis_inferred": o.basis_inferred,
                        "amount": _fmt_decimal(o.amount) or "0",
                        "amount_eur": _int_eur(o.amount, o.unit),
                        "precision_eur": o.precision_eur,
                        "source_schedule": o.schedule,
                        "source_kind": o.source_kind,
                        "source_plan_year": o.source_plan_year,
                        "supplement": o.source_supplement,
                        "document_sha256": o.document_sha256,
                        "page": o.page,
                        "source_line": o.source_line,
                        "footnote": o.footnote,
                    }
                    for o in group
                    if o is not winner
                ]

                # Propagate verbatim table footnote when winner's own table carries a footnote
                # explicitly linked to this (schedule, row_key) in an earlier document.
                winner_doc_key = (
                    winner.source_kind,
                    winner.source_plan_year,
                    winner.source_supplement,
                    winner.document_sha256,
                )
                point_footnote = winner.footnote
                if point_footnote is None and winner.schedule == skey:
                    wt_self = table_by_doc_key.get(winner_doc_key)
                    known_fns = row_known_footnotes.get(rkey, set())
                    if wt_self is not None and known_fns:
                        point_footnote = next(
                            (
                                text
                                for text in wt_self.footnotes.values()
                                if text in known_fns or any(text in kf for kf in known_fns)
                            ),
                            None,
                        )

                def_change: dict[str, Any] | None = None
                form_regime_toks = regime_tokens.get(skey, ())
                if (
                    point_footnote
                    and form_regime_toks
                    and any(tok in point_footnote.lower() for tok in form_regime_toks)
                ):
                    def_change = {
                        "kind": "accounting_regime",
                        "note": point_footnote,
                        "note_en": "Figures reported under the preceding accounting regime.",
                    }
                elif (
                    (skey, rkey) in tp_opening_keys
                    and winner.fiscal_year is not None
                    and (skey, winner.fiscal_year) in tp_breaks_by_year
                ):
                    bchk = tp_breaks_by_year[(skey, winner.fiscal_year)]
                    def_change = {
                        "kind": "opening_balance_break",
                        "note": bchk.note
                        or "Anfangsbestand weicht vom Endbestand des Vorjahres ab.",
                        "note_en": (
                            bchk.note_en
                            or "Opening balance does not equal the preceding year's closing balance."
                        ),
                    }
                if def_change is not None:
                    bkey = (winner.fiscal_year, def_change["kind"])
                    if bkey not in seen_breaks:
                        seen_breaks.add(bkey)
                        breaks_out.append(
                            {
                                "fiscal_year": winner.fiscal_year,
                                "kind": def_change["kind"],
                                "note": def_change["note"],
                                "note_en": def_change["note_en"],
                            }
                        )

                # Dynamic / instance-mapped rows: emit definition_change when printed_label changes
                # across years, excluding year-generated dynamic rows (e.g. ve_plan_2024 whose
                # printed label shifts mechanically from "Haushaltsjahr 2024" to "2024").
                dyn_prefix = sched_form.dynamic_row_key_prefix if sched_form is not None else ""
                is_year_generated_row = bool(
                    dyn_prefix
                    and rkey.startswith(dyn_prefix)
                    and len(rkey) == len(dyn_prefix) + 4
                    and rkey[len(dyn_prefix) :].isdigit()
                )
                if (
                    rkey not in fixed_form_row_keys
                    and not is_year_generated_row
                    and winner.printed_label
                ):
                    cur_dyn_label = " ".join(winner.printed_label.split())
                    if prev_dynamic_label is not None and cur_dyn_label != prev_dynamic_label:
                        lbl_note_de = (
                            f"Gedruckte Zeilenbezeichnung geändert von „{prev_dynamic_label}“ "
                            f"zu „{cur_dyn_label}“."
                        )
                        lbl_note_en = (
                            f"Printed row label changed from '{prev_dynamic_label}' "
                            f"to '{cur_dyn_label}'."
                        )
                        lbl_mark = {
                            "kind": "definition_change",
                            "note": lbl_note_de,
                            "note_en": lbl_note_en,
                        }
                        if def_change is None:
                            def_change = lbl_mark
                        dc_bkey = (winner.fiscal_year, "definition_change")
                        if dc_bkey not in seen_breaks:
                            seen_breaks.add(dc_bkey)
                            breaks_out.append(
                                {
                                    "fiscal_year": winner.fiscal_year,
                                    "kind": "definition_change",
                                    "note": lbl_note_de,
                                    "note_en": lbl_note_en,
                                }
                            )
                    prev_dynamic_label = cur_dyn_label

                # Scope change on total rows: state strictly which component rows were populated
                # before and are empty after (or newly populated), claiming no unprinted reason.
                if (
                    rkey in sum_addends_by_total
                    and winner.schedule == skey
                    and winner.as_of_date is not None
                ):
                    add_keys = sum_addends_by_total[rkey]
                    w_filled = {
                        k
                        for k in add_keys
                        if winner.as_of_date in doc_row_dates.get((winner_doc_key, k), set())
                    }
                    earlier_same_sched = sorted(
                        (
                            o
                            for o in group
                            if o is not winner and o.schedule == skey and o.amount != winner.amount
                        ),
                        key=lambda o: (o.source_plan_year, o.source_supplement or 0),
                        reverse=True,
                    )
                    for other_obs in earlier_same_sched:
                        o_doc_key = (
                            other_obs.source_kind,
                            other_obs.source_plan_year,
                            other_obs.source_supplement,
                            other_obs.document_sha256,
                        )
                        o_filled = {
                            k
                            for k in add_keys
                            if winner.as_of_date in doc_row_dates.get((o_doc_key, k), set())
                        }
                        dropped = [k for k in add_keys if k in o_filled and k not in w_filled]
                        added = [k for k in add_keys if k in w_filled and k not in o_filled]
                        if not dropped and not added:
                            continue
                        o_de = _doc_label_de(
                            other_obs.source_kind,
                            other_obs.source_plan_year,
                            other_obs.source_supplement,
                        )
                        o_en = _doc_label_en(
                            other_obs.source_kind,
                            other_obs.source_plan_year,
                            other_obs.source_supplement,
                        )
                        parts_de: list[str] = []
                        parts_en: list[str] = []
                        if dropped:
                            d_de = ", ".join(row_label_de_by_key.get(k, k) for k in dropped)
                            d_en = ", ".join(
                                f"{row_label_en_by_key.get(k, k)} ({k})" for k in dropped
                            )
                            parts_de.append(
                                f"Gegenüber {o_de} nicht mehr belegte Teilzeilen: {d_de}."
                            )
                            parts_en.append(
                                f"Compared with {o_en}, rows filled before and empty after: {d_en}."
                            )
                        if added:
                            a_de = ", ".join(row_label_de_by_key.get(k, k) for k in added)
                            a_en = ", ".join(
                                f"{row_label_en_by_key.get(k, k)} ({k})" for k in added
                            )
                            parts_de.append(f"Gegenüber {o_de} neu belegte Teilzeilen: {a_de}.")
                            parts_en.append(
                                f"Compared with {o_en}, newly populated component rows: {a_en}."
                            )
                        sc_mark = {
                            "kind": "scope_change",
                            "note": " ".join(parts_de),
                            "note_en": " ".join(parts_en),
                        }
                        sc_bkey = (winner.fiscal_year, "scope_change")
                        if sc_bkey not in seen_breaks:
                            seen_breaks.add(sc_bkey)
                            breaks_out.append(
                                {
                                    "fiscal_year": winner.fiscal_year,
                                    "kind": "scope_change",
                                    "note": sc_mark["note"],
                                    "note_en": sc_mark["note_en"],
                                }
                            )
                        if def_change is None:
                            def_change = sc_mark
                        break

                pt_status = _point_status(
                    winner.source_kind,
                    winner.basis,
                    source_supplement=winner.source_supplement,
                )
                basis_note_de = _UNSTATED_BASIS_NOTE_DE if pt_status == "unstated" else None
                basis_note_en = _UNSTATED_BASIS_NOTE_EN if pt_status == "unstated" else None
                if pt_status == "plan" and cmean == "maturity_year":
                    chg_obs = unapplied_supp_changes.get(
                        (
                            rkey,
                            winner.source_plan_year,
                            winner.fiscal_year,
                            winner.maturity_year,
                            winner.maturity_open_ended,
                        )
                    )
                    if chg_obs is not None:
                        s_de = _doc_label_de(
                            chg_obs.source_kind,
                            chg_obs.source_plan_year,
                            chg_obs.source_supplement,
                        )
                        s_en = _doc_label_en(
                            chg_obs.source_kind,
                            chg_obs.source_plan_year,
                            chg_obs.source_supplement,
                        )
                        amt_str = _fmt_decimal(chg_obs.amount) or "0"
                        signed = f"+{amt_str}" if chg_obs.amount > 0 else amt_str
                        basis_note_de = (
                            f"{s_de} weist eine Veränderung von {signed} EUR ohne gedruckten "
                            "neuen Gesamtbetrag aus; ausgewiesen ist der Ansatz vor Nachtrag "
                            "(siehe Spalte Veränderung)."
                        )
                        basis_note_en = (
                            f"{s_en} prints a change of {signed} EUR without printing a new "
                            "total; the figure shown is the pre-supplement plan amount "
                            "(see the change series)."
                        )
                points_out.append(
                    {
                        "fiscal_year": winner.fiscal_year,
                        "as_of_date": winner.as_of_date.isoformat() if winner.as_of_date else None,
                        "maturity_year": winner.maturity_year,
                        "maturity_open_ended": winner.maturity_open_ended,
                        "status": pt_status,
                        "basis": winner.basis,
                        "basis_inferred": winner.basis_inferred,
                        "basis_note": basis_note_de,
                        "basis_note_en": basis_note_en,
                        "amount": _fmt_decimal(winner.amount) or "0",
                        "amount_eur": _int_eur(winner.amount, winner.unit),
                        "precision_eur": winner.precision_eur,
                        "source_schedule": winner.schedule,
                        "source_kind": winner.source_kind,
                        "source_plan_year": winner.source_plan_year,
                        "supplement": winner.source_supplement,
                        "document_sha256": winner.document_sha256,
                        "page": winner.page,
                        "source_line": winner.source_line,
                        "footnote": point_footnote,
                        "others": others,
                        "definition_change": def_change,
                    }
                )

            row_spec = (
                next((rs for rs in sched_form.rows if rs.key == rkey), None)
                if sched_form is not None
                else None
            )
            best_printed_label = lead_obs.printed_label
            if best_printed_label is None:
                best_printed_label = next(
                    (o.printed_label for o in reversed(obs_list) if o.printed_label is not None),
                    None,
                )
            series_list.append(
                {
                    "row_key": rkey,
                    "column_meaning": cmean,
                    "printed_label": best_printed_label,
                    "label_de": row_spec.label_de if row_spec is not None else None,
                    "label_en": row_spec.label_en if row_spec is not None else None,
                    "section": lead_obs.section,
                    "is_total": lead_obs.is_total,
                    "unit": lead_obs.unit,
                    "points": points_out,
                    "breaks": breaks_out,
                }
            )

        schedules_out.append(
            {
                "key": skey,
                "legal_reference": lead_tbl.legal_reference,
                "title": lead_tbl.title,
                "tables": table_summaries,
                "series": series_list,
            }
        )

    checks_out = [
        {
            "schedule": c.schedule,
            "check_kind": c.check_kind,
            "subject": c.subject,
            "fiscal_year": c.fiscal_year,
            "as_of_date": c.as_of_date.isoformat() if c.as_of_date else None,
            "status": c.status,
            "expected_amount": _fmt_decimal(c.expected_amount),
            "observed_amount": _fmt_decimal(c.observed_amount),
            "diff_amount": _fmt_decimal(c.diff_amount),
            "tolerance": _fmt_decimal(c.tolerance),
            "unit": c.unit,
            "source_kind": c.source_kind,
            "source_plan_year": c.source_plan_year,
            "supplement": c.source_supplement,
            "document_sha256": c.document_sha256,
            "page": c.page,
            "source_line": c.source_line,
            "other_schedule": c.other_schedule,
            "other_document_sha256": c.other_document_sha256,
            "other_page": c.other_page,
            "observed_basis": c.observed_basis,
            "expected_basis": c.expected_basis,
            "note": c.note,
            "note_en": c.note_en,
        }
        for c in data.schedule_checks
    ]

    unreadable_out: list[dict[str, Any]] = []
    for doc in data.documents:
        for entry in doc.schedules_unreadable:
            u_item: dict[str, Any] = {
                "plan_year": doc.plan_year,
                "supplement": doc.supplement,
                "document_sha256": doc.sha256,
                "title": doc.title,
                "page": None if entry.get("page") is None else int(entry["page"]),
                "schedule": str(entry["schedule"]),
                "reason": str(entry["reason"]),
            }
            if entry.get("page_end") is not None:
                u_item["page_end"] = int(entry["page_end"])
            unreadable_out.append(u_item)

    debt_per_res = compute_debt_per_resident(
        schedules_out, ars=ars, population=population, profile=data.profile
    )

    return {
        "release": release_dict,
        "area": area_dict,
        "schedules": schedules_out,
        "checks": checks_out,
        "unreadable": unreadable_out,
        "debt_per_resident": debt_per_res,
    }
