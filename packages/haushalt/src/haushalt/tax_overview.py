"""Map, verify, and reconcile preliminary-report tax overview tables (§ 6 (1) no. 1 GemHVO).

Pure domain logic shared between :mod:`haushalt.load` and :mod:`haushalt.release`:
- :func:`map_tax_overviews` converts :class:`budget_pdf.tax_overview.TaxOverviewTable`
  objects into validated database rows for ``haushalt.tax_overview_table`` and
  ``haushalt.tax_overview_amount``.
- :func:`reconcile_tax_overviews` applies reviewed ``[[tax_overview_column]]``
  corrections from ``corrections.toml``, classifies unlabeled columns from
  older layouts, checks every ``result`` column against released annual
  accounts' single accounts (letting annual accounts win wherever they differ
  by more than rounding of 1,000 EUR), and selects one canonical figure per
  ``(line_code, fiscal_year)`` (newest verified result, else newest plan) while
  keeping all other observations.

Knows no municipality, year, page, or document filename.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from haushalt.instance import CorrectionsError, TaxOverviewCell, TaxOverviewColumn
from haushaltsrecht import StateProfile
from malenter.reading import Reading, TaxOverviewTable
from malenter.statement_checks import check_tax_overview

ALLOWED_SECTIONS = frozenset({"revenue", "levy", "balance"})
ALLOWED_KINDS = frozenset({"result", "plan"})
ALLOWED_CHECK_STATUSES = frozenset({"exact", "rounding"})
# Rounding tolerance when comparing 1,000-EUR overview figures against cent-exact annual accounts.
ACCOUNTS_ROUNDING_TOLERANCE_CENTS = 100_000  # 1,000.00 EUR


def _round_cents_half_away_from_zero(cents: int) -> int:
    if cents >= 0:
        return (cents + 50) // 100
    return -((-cents + 50) // 100)


def _format_tax_overview_notes(table: TaxOverviewTable, status_notes: Sequence[str]) -> str | None:
    parts = [*table.problems, *status_notes, *table.notes]
    if not parts:
        return None
    return "; ".join(parts)


@dataclass(frozen=True)
class MappedTaxOverviewAmount:
    """One row for ``haushalt.tax_overview_amount``."""

    position: int
    line_code: str
    section: str
    is_total: bool
    label: str
    column_pos: int
    fiscal_year: int
    printed_kind: str | None
    raw_kind: str | None
    footnote_marks: tuple[str, ...]
    amount_eur: int


@dataclass(frozen=True)
class MappedTaxOverviewTable:
    """One row for ``haushalt.tax_overview_table`` with its cell amounts."""

    page: int
    unit_eur: int
    check_status: str
    check_notes: str | None
    footnotes_json: str | None
    amounts: tuple[MappedTaxOverviewAmount, ...]


def map_tax_overviews(
    reading: Reading,
    *,
    profile: StateProfile,
) -> tuple[MappedTaxOverviewTable, ...]:
    """Convert all tax-overview tables in ``reading`` into validated DB row bundles."""
    mapped: list[MappedTaxOverviewTable] = []
    for table in reading.tax_overviews:
        verdict = check_tax_overview(table, profile=profile)
        finding_notes = [
            f"line {f.line_code} ({f.fiscal_year}): printed {f.printed_teur} TEUR, "
            f"computed {f.computed_teur} TEUR"
            for f in verdict.findings
        ]
        check_notes = _format_tax_overview_notes(table, [*verdict.missing, *finding_notes])
        footnotes_json = (
            json.dumps(table.footnotes, ensure_ascii=False, sort_keys=True)
            if table.footnotes
            else None
        )
        col_by_pos = {col.position: col for col in table.columns}
        cells: list[MappedTaxOverviewAmount] = []
        for pos, line in enumerate(table.lines, 1):
            for col_pos, amount_teur in sorted(line.amounts_teur.items()):
                col = col_by_pos[col_pos]
                cells.append(
                    MappedTaxOverviewAmount(
                        position=pos,
                        line_code=line.code,
                        section=line.section,
                        is_total=line.is_total,
                        label=line.label,
                        column_pos=col_pos,
                        fiscal_year=col.fiscal_year,
                        printed_kind=col.printed_kind,
                        raw_kind=col.raw_kind,
                        footnote_marks=col.footnote_marks,
                        amount_eur=amount_teur * table.unit_eur,
                    )
                )
        mapped.append(
            MappedTaxOverviewTable(
                page=table.page,
                unit_eur=table.unit_eur,
                check_status=verdict.status,
                check_notes=check_notes,
                footnotes_json=footnotes_json,
                amounts=tuple(cells),
            )
        )
    return tuple(mapped)


@dataclass(frozen=True)
class LoadedTaxOverviewAmount:
    """One cell loaded from ``haushalt.tax_overview_amount``."""

    position: int
    line_code: str
    section: str
    is_total: bool
    label: str
    column_pos: int
    fiscal_year: int
    printed_kind: str | None
    raw_kind: str | None
    footnote_marks: tuple[str, ...]
    amount_eur: int


@dataclass(frozen=True)
class LoadedTaxOverviewTable:
    """One tax-overview table loaded from ``haushalt.tax_overview_table`` with document metadata."""

    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    document_title: str
    page: int
    unit_eur: int
    check_status: str
    check_notes: str | None
    footnotes: Mapping[str, str]
    amounts: tuple[LoadedTaxOverviewAmount, ...]


@dataclass(frozen=True)
class AccountsSingleAccount:
    """One actual single-account figure from released annual accounts."""

    fiscal_year: int
    item_no: str
    amount_cents: int
    document_sha256: str
    page: int


@dataclass(frozen=True)
class TaxOverviewAccountsDiff:
    """One discrepancy beyond rounding between a tax-overview result column and annual accounts."""

    fiscal_year: int
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    page: int
    line_code: str
    account: str
    printed_eur: int
    accounts_eur: int
    accounts_cents: int
    diff_eur: int
    overridden: bool

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this accounts-comparison discrepancy for ``manifest.json``."""
        return {
            "fiscal_year": self.fiscal_year,
            "source_plan_year": self.source_plan_year,
            "supplement": self.source_supplement,
            "document": self.document_sha256,
            "page": self.page,
            "line_code": self.line_code,
            "account": self.account,
            "printed_eur": self.printed_eur,
            "accounts_eur": self.accounts_eur,
            "diff_eur": self.diff_eur,
            "overridden": self.overridden,
        }


@dataclass(frozen=True)
class TaxOverviewCorrectionRecord:
    """One visible column-head correction or annual-accounts override."""

    kind: str  # "column_head" | "accounts_override" | "accounts_diff"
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
    note_en: str | None
    reason: str = ""

    def to_manifest_dict(self) -> dict[str, Any]:
        """Serialise this correction entry for ``manifest.json``."""
        entry: dict[str, Any] = {
            "kind": self.kind,
            "fiscal_year": self.fiscal_year,
            "source_plan_year": self.source_plan_year,
            "supplement": self.source_supplement,
            "document": self.document_sha256,
            "page": self.page,
            "printed_head": self.printed_head,
            "resolved_kind": self.resolved_kind,
            "note": self.note,
        }
        if self.reason:
            entry["reason"] = self.reason
        if self.line_code is not None:
            entry["line_code"] = self.line_code
        if self.printed_eur is not None:
            entry["printed_eur"] = self.printed_eur
        if self.accounts_eur is not None:
            entry["accounts_eur"] = self.accounts_eur
        if self.note_en is not None:
            entry["note_en"] = self.note_en
        return entry


@dataclass(frozen=True)
class TaxOverviewSourceRef:
    """One printed source document and page contributing to a calculated total."""

    source_kind: str
    source_plan_year: int
    source_supplement: int | None
    document_sha256: str
    page: int

    def to_dict(self) -> dict[str, Any]:
        """Serialise for JSON storage and read-API answers."""
        return {
            "source_kind": self.source_kind,
            "source_plan_year": self.source_plan_year,
            "supplement": self.source_supplement,
            "document_sha256": self.document_sha256,
            "page": self.page,
        }


def serialize_calculated_sources(sources: Sequence[TaxOverviewSourceRef]) -> str | None:
    """Serialise ``calculated_sources`` to deterministic JSON, or ``None`` when empty."""
    if not sources:
        return None
    return json.dumps([s.to_dict() for s in sources], ensure_ascii=False, separators=(",", ":"))


def parse_calculated_sources(raw: str | None) -> tuple[TaxOverviewSourceRef, ...]:
    """Parse ``calculated_sources`` JSON from ``published.haushalt_tax_overview``."""
    if not raw:
        return ()
    parsed = json.loads(raw)
    return tuple(
        TaxOverviewSourceRef(
            source_kind=str(item["source_kind"]),
            source_plan_year=int(item["source_plan_year"]),
            source_supplement=(None if item.get("supplement") is None else int(item["supplement"])),
            document_sha256=str(item["document_sha256"]).strip(),
            page=int(item["page"]),
        )
        for item in parsed
    )


@dataclass(frozen=True)
class ReleasedTaxOverviewRow:
    """One row for ``published.haushalt_tax_overview``."""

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
    footnote: str | None
    calculated_sources: tuple[TaxOverviewSourceRef, ...] = ()


@dataclass(frozen=True)
class TaxOverviewUncomparedLine:
    """One non-total result line that could not be compared against annual accounts."""

    fiscal_year: int
    line_code: str
    account: str | None
    reason: str  # "no_single_account" | "missing_in_accounts"


@dataclass(frozen=True)
class TaxOverviewReconciliation:
    """Complete output of reconciling all loaded tax-overview tables for one release."""

    rows: tuple[ReleasedTaxOverviewRow, ...]
    corrections: tuple[TaxOverviewCorrectionRecord, ...]
    accounts_diffs: tuple[TaxOverviewAccountsDiff, ...]
    skipped_tables: tuple[tuple[int, int | None, int, str], ...] = ()
    unapplied_corrections: tuple[str, ...] = ()
    uncompared_lines: tuple[TaxOverviewUncomparedLine, ...] = ()
    classified_unlabeled: tuple[tuple[int, int | None, int, int, str], ...] = ()


_FINDING_NOTE_RE = re.compile(
    r"^line\s+(\S+)\s+\((\d{4})\):\s+printed\s+(-?\d+)\s+TEUR,\s+computed\s+(-?\d+)\s+TEUR$"
)


def _is_rounding_finding_note(
    table: LoadedTaxOverviewTable, note: str, *, profile: StateProfile
) -> bool:
    """Return True when ``note`` is a subtotal/balance finding within rounding tolerance."""
    match = _FINDING_NOTE_RE.fullmatch(note)
    if match is None:
        return False
    line_code, fy_str, printed_str, computed_str = match.groups()
    fiscal_year = int(fy_str)
    diff = abs(int(printed_str) - int(computed_str))
    if line_code == profile.tax_overview_form.balance_code:
        return diff <= 1
    if line_code == profile.tax_overview_form.revenue_total_code:
        section = "revenue"
    elif line_code == profile.tax_overview_form.levy_total_code:
        section = "levy"
    else:
        return False
    component_count = sum(
        1
        for cell in table.amounts
        if cell.fiscal_year == fiscal_year and cell.section == section and not cell.is_total
    )
    return diff <= max(1, component_count)


def _table_passes_after_head_fixes(
    table: LoadedTaxOverviewTable,
    fixed_raw_heads: Mapping[int, str],
    *,
    profile: StateProfile,
) -> bool:
    """Return True when a table's check passes after resolving reviewed column-head typos."""
    if table.check_status in ALLOWED_CHECK_STATUSES:
        return True
    if table.check_status != "incomplete" or not table.check_notes:
        return False
    # Allow promoting an `incomplete` table when EVERY problem in check_notes is either an
    # unknown column head with an explicit reviewed `[[tax_overview_column]]` fix, an
    # informational header note, or a subtotal/balance finding within rounding tolerance.
    remaining: list[str] = []
    for raw_note in table.check_notes.split("; "):
        note = raw_note.strip()
        if not note:
            continue
        if "non-sequential column numbers" in note or note == "columns read by headers":
            continue
        if _is_rounding_finding_note(table, note, profile=profile):
            continue
        matched_fix = False
        for fy, raw_head in fixed_raw_heads.items():
            if f"unknown column head {raw_head!r} for year {fy}" in note:
                matched_fix = True
                break
        if not matched_fix:
            remaining.append(note)
    return len(remaining) == 0


def _resolve_footnote_text(
    marks: Sequence[str],
    footnotes: Mapping[str, str],
) -> str | None:
    texts = [footnotes[m].strip() for m in marks if m in footnotes and footnotes[m].strip()]
    if not texts:
        return None
    return "; ".join(dict.fromkeys(texts))


def _compare_column_against_accounts(
    col_cells: Sequence[LoadedTaxOverviewAmount],
    accounts_year: Mapping[str, AccountsSingleAccount],
    *,
    profile: StateProfile,
) -> tuple[int, list[tuple[LoadedTaxOverviewAmount, AccountsSingleAccount]]]:
    """Compare single-account lines in one column against annual accounts.

    Returns ``(checked_count, diffs)`` where each diff exceeds
    :data:`ACCOUNTS_ROUNDING_TOLERANCE_CENTS` (1,000 EUR).
    """
    checked = 0
    diffs: list[tuple[LoadedTaxOverviewAmount, AccountsSingleAccount]] = []
    for cell in col_cells:
        spec = profile.catalogue_by_code.get(cell.line_code)
        if spec is None or spec.account is None:
            continue
        acct = accounts_year.get(spec.account)
        if acct is None:
            continue
        checked += 1
        if abs(cell.amount_eur * 100 - acct.amount_cents) > ACCOUNTS_ROUNDING_TOLERANCE_CENTS:
            diffs.append((cell, acct))
    return checked, diffs


def _classify_unlabeled_column(
    *,
    fiscal_year: int,
    source_plan_year: int,
    footnote_text: str | None,
    col_cells: Sequence[LoadedTaxOverviewAmount],
    accounts_by_year: Mapping[int, Mapping[str, AccountsSingleAccount]],
    profile: StateProfile,
) -> str:
    """Classify an unlabeled column (from older plan layouts) as ``result`` or ``plan``."""
    if fiscal_year >= source_plan_year:
        return "plan"
    accounts_year = accounts_by_year.get(fiscal_year)
    if accounts_year:
        checked, diffs = _compare_column_against_accounts(col_cells, accounts_year, profile=profile)
        if checked > 0:
            if not diffs:
                return "result"
            # A column whose lines agree with annual accounts on at least half
            # of compared items with at most 2 isolated exceptions is a result column
            # so each specific discrepancy is flagged rather than hiding the whole
            # column as a plan (also when fiscal_year == source_plan_year - 1).
            if len(diffs) > 2 or len(diffs) * 2 > checked:
                return "plan"
            return "result"
    if footnote_text and "kameral" in footnote_text.lower():
        return "result"
    if fiscal_year <= source_plan_year - 2:
        return "result"
    return "plan"


def _source_recency_key(
    source_plan_year: int,
    source_supplement: int | None,
    source_kind: str,
    document_sha256: str | None,
) -> tuple[int, int, int, str]:
    kind_rank = {"budget_plan": 1, "supplementary_budget": 2, "annual_accounts": 0}.get(
        source_kind, 0
    )
    return (source_plan_year, source_supplement or 0, kind_rank, document_sha256 or "")


def reconcile_tax_overviews(
    tables: Sequence[LoadedTaxOverviewTable],
    *,
    accounts_by_year: Mapping[int, Mapping[str, AccountsSingleAccount]],
    column_corrections: Sequence[TaxOverviewColumn],
    ars: str,
    cell_corrections: Sequence[TaxOverviewCell] = (),
    profile: StateProfile,
) -> TaxOverviewReconciliation:
    """Reconcile all loaded tax-overview tables against annual accounts and corrections.

    Args:
        tables: Loaded tax-overview tables across passing plans and applied supplements.
        accounts_by_year: Mapping ``fiscal_year -> {item_no -> AccountsSingleAccount}``
            from released annual accounts.
        column_corrections: Reviewed ``[[tax_overview_column]]`` entries from
            ``corrections.toml``.
        ars: 12-digit municipal regional key.
        cell_corrections: Optional reviewed ``[[tax_overview_cell]]`` discrepancy
            notes from ``corrections.toml``.

    Returns:
        :class:`TaxOverviewReconciliation` holding all published rows (selected and
        kept), visible correction records, accounts discrepancies, skipped tables,
        unapplied corrections for unloaded/held-back documents, uncompared result
        lines, and unlabeled-column classifications.

    Raises:
        CorrectionsError: If any correction targets a document that IS loaded but
            fails to match its ``page``, ``fiscal_year``, ``printed_head``, or
            ``printed_eur``.
    """
    unapplied_corrections: list[str] = []
    if not tables:
        for corr in column_corrections:
            unapplied_corrections.append(f"[[tax_overview_column]] ({corr.describe()})")
        for cell_corr in cell_corrections:
            unapplied_corrections.append(f"[[tax_overview_cell]] ({cell_corr.describe()})")
        return TaxOverviewReconciliation(
            rows=(),
            corrections=(),
            accounts_diffs=(),
            unapplied_corrections=tuple(unapplied_corrections),
        )

    # Index tables by (plan_year, supplement, page) and track loaded document keys.
    loaded_docs: set[tuple[int, int | None]] = set()
    tables_by_key: dict[tuple[int, int | None, int], LoadedTaxOverviewTable] = {}
    for tbl in tables:
        loaded_docs.add((tbl.source_plan_year, tbl.source_supplement))
        tables_by_key[(tbl.source_plan_year, tbl.source_supplement, tbl.page)] = tbl

    corr_by_table_col: dict[tuple[int, int | None, int, int], TaxOverviewColumn] = {}
    fixed_heads_by_table: dict[tuple[int, int | None, int], dict[int, str]] = defaultdict(dict)
    for corr in column_corrections:
        if (corr.plan_year, corr.supplement) not in loaded_docs:
            unapplied_corrections.append(f"[[tax_overview_column]] ({corr.describe()})")
            continue
        tkey = (corr.plan_year, corr.supplement, corr.page)
        tbl = tables_by_key.get(tkey)
        if tbl is None:
            msg = (
                f"[[tax_overview_column]] matched no loaded tax-overview table ({corr.describe()})"
            )
            raise CorrectionsError(msg)
        col_cells = [a for a in tbl.amounts if a.fiscal_year == corr.fiscal_year]
        if not col_cells:
            msg = f"[[tax_overview_column]] matched no column for fiscal_year ({corr.describe()})"
            raise CorrectionsError(msg)
        raw_head = col_cells[0].raw_kind
        if raw_head != corr.printed_head:
            msg = (
                f"[[tax_overview_column]] printed_head mismatch ({corr.describe()}): "
                f"expected {corr.printed_head!r}, loaded {raw_head!r}"
            )
            raise CorrectionsError(msg)
        corr_by_table_col[(*tkey, corr.fiscal_year)] = corr
        if raw_head is not None:
            fixed_heads_by_table[tkey][corr.fiscal_year] = raw_head

    cell_corr_by_key: dict[tuple[int, int | None, int, int, str], TaxOverviewCell] = {}
    for cell_corr in cell_corrections:
        if (cell_corr.plan_year, cell_corr.supplement) not in loaded_docs:
            unapplied_corrections.append(f"[[tax_overview_cell]] ({cell_corr.describe()})")
            continue
        tkey = (cell_corr.plan_year, cell_corr.supplement, cell_corr.page)
        tbl = tables_by_key.get(tkey)
        if tbl is None:
            msg = (
                f"[[tax_overview_cell]] matched no loaded tax-overview table "
                f"({cell_corr.describe()})"
            )
            raise CorrectionsError(msg)
        matching_cells = [
            a
            for a in tbl.amounts
            if a.fiscal_year == cell_corr.fiscal_year and a.line_code == cell_corr.line_code
        ]
        if not matching_cells:
            msg = (
                f"[[tax_overview_cell]] matched no cell for fiscal_year/line_code "
                f"({cell_corr.describe()})"
            )
            raise CorrectionsError(msg)
        loaded_eur = matching_cells[0].amount_eur
        if loaded_eur != cell_corr.printed_eur:
            msg = (
                f"[[tax_overview_cell]] printed_eur mismatch ({cell_corr.describe()}): "
                f"expected {cell_corr.printed_eur}, loaded {loaded_eur}"
            )
            raise CorrectionsError(msg)
        accounts_year = accounts_by_year.get(cell_corr.fiscal_year)
        if not accounts_year:
            unapplied_corrections.append(
                f"[[tax_overview_cell]] ({cell_corr.describe()}; "
                f"annual accounts {cell_corr.fiscal_year} not loaded)"
            )
            continue
        spec = profile.catalogue_by_code.get(cell_corr.line_code)
        acct = accounts_year.get(spec.account) if spec is not None and spec.account else None
        if acct is None:
            msg = (
                f"[[tax_overview_cell]] line has no matching single account in annual accounts "
                f"{cell_corr.fiscal_year} ({cell_corr.describe()})"
            )
            raise CorrectionsError(msg)
        accounts_eur = _round_cents_half_away_from_zero(acct.amount_cents)
        if cell_corr.accounts_eur != accounts_eur:
            msg = (
                f"[[tax_overview_cell]] accounts_eur mismatch ({cell_corr.describe()}): "
                f"expected {cell_corr.accounts_eur}, annual accounts report {accounts_eur}"
            )
            raise CorrectionsError(msg)
        if abs(loaded_eur * 100 - acct.amount_cents) <= ACCOUNTS_ROUNDING_TOLERANCE_CENTS:
            msg = (
                f"[[tax_overview_cell]] stale entry ({cell_corr.describe()}): "
                f"printed {loaded_eur} EUR already agrees with annual accounts "
                f"{accounts_eur} EUR within rounding"
            )
            raise CorrectionsError(msg)
        cell_corr_by_key[(*tkey, cell_corr.fiscal_year, cell_corr.line_code)] = cell_corr

    correction_records: list[TaxOverviewCorrectionRecord] = []
    accounts_diffs: list[TaxOverviewAccountsDiff] = []
    # Map accounts_diffs index -> correction_records index for reviewed [[tax_overview_cell]]
    # entries so only diffs where annual accounts actually took precedence are published as
    # `accounts_override`, while superseded older-plan diffs keep `accounts_diff` (R2 L3).
    cell_corr_record_by_diff_idx: dict[int, int] = {}
    skipped_tables: list[tuple[int, int | None, int, str]] = []
    uncompared_by_key: dict[tuple[int, str], TaxOverviewUncomparedLine] = {}
    classified_unlabeled: list[tuple[int, int | None, int, int, str]] = []

    # Candidate observations grouped by (line_code, fiscal_year).
    # Tuple stores: (row_without_selected, differs_from_accounts)
    candidates: dict[tuple[str, int], list[tuple[ReleasedTaxOverviewRow, bool]]] = defaultdict(list)
    # Potential annual-accounts fallback per (line_code, fiscal_year) when the newest
    # overview `result` itself disagrees with released annual accounts.
    accounts_fallback_by_key: dict[
        tuple[str, int],
        tuple[
            ReleasedTaxOverviewRow,
            list[int],
            list[tuple[LoadedTaxOverviewTable, LoadedTaxOverviewAmount, int, str | None]],
        ],
    ] = {}
    seen_pk: set[tuple[str, int, str, int, str]] = set()
    # A two-year budget document loaded under both plan years stores its preliminary-report
    # tax overview table on each load. Deduplicate by (document_sha256, page) so shared tables
    # are reconciled once while still honoring any correction anchored to either plan year.
    ordered_tables = sorted(
        tables,
        key=lambda t: (t.source_plan_year, t.source_supplement or 0, t.page, t.document_sha256),
    )
    canonical_tkey_by_doc_page: dict[tuple[str, int], tuple[int, int | None, int]] = {}
    deduped_tables: list[LoadedTaxOverviewTable] = []
    for tbl in ordered_tables:
        doc_page_key = (tbl.document_sha256, tbl.page)
        tkey = (tbl.source_plan_year, tbl.source_supplement, tbl.page)
        canon = canonical_tkey_by_doc_page.get(doc_page_key)
        if canon is None:
            canonical_tkey_by_doc_page[doc_page_key] = tkey
            deduped_tables.append(tbl)
            continue
        # Merge any corrections anchored to the sibling plan year onto the canonical key.
        for fy, raw_head in fixed_heads_by_table.get(tkey, {}).items():
            fixed_heads_by_table[canon].setdefault(fy, raw_head)
        for (py, supp_no, pg, fy), col_corr in list(corr_by_table_col.items()):
            if (py, supp_no, pg) == tkey:
                corr_by_table_col.setdefault((*canon, fy), col_corr)
        for (py, supp_no, pg, fy, lc), cell_corr in list(cell_corr_by_key.items()):
            if (py, supp_no, pg) == tkey:
                cell_corr_by_key.setdefault((*canon, fy, lc), cell_corr)

    for tbl in deduped_tables:
        tkey = (tbl.source_plan_year, tbl.source_supplement, tbl.page)
        if not _table_passes_after_head_fixes(
            tbl, fixed_heads_by_table.get(tkey, {}), profile=profile
        ):
            skipped_tables.append(
                (
                    tbl.source_plan_year,
                    tbl.source_supplement,
                    tbl.page,
                    tbl.check_notes or tbl.check_status,
                )
            )
            continue

        by_col_year: dict[int, list[LoadedTaxOverviewAmount]] = defaultdict(list)
        for cell in tbl.amounts:
            by_col_year[cell.fiscal_year].append(cell)

        for fiscal_year in sorted(by_col_year):
            col_cells = by_col_year[fiscal_year]
            first = col_cells[0]
            footnote_text = _resolve_footnote_text(first.footnote_marks, tbl.footnotes)
            corr = corr_by_table_col.get((*tkey, fiscal_year))

            if corr is not None:
                resolved_kind = corr.corrected_kind
                correction_records.append(
                    TaxOverviewCorrectionRecord(
                        kind="column_head",
                        fiscal_year=fiscal_year,
                        source_plan_year=tbl.source_plan_year,
                        source_supplement=tbl.source_supplement,
                        document_sha256=tbl.document_sha256,
                        page=tbl.page,
                        printed_head=first.raw_kind,
                        resolved_kind=resolved_kind,
                        line_code=None,
                        printed_eur=None,
                        accounts_eur=None,
                        note=corr.note,
                        note_en=corr.note_en,
                        reason=corr.reason,
                    )
                )
            elif first.printed_kind is not None:
                resolved_kind = first.printed_kind
            else:
                resolved_kind = _classify_unlabeled_column(
                    fiscal_year=fiscal_year,
                    source_plan_year=tbl.source_plan_year,
                    footnote_text=footnote_text,
                    col_cells=col_cells,
                    accounts_by_year=accounts_by_year,
                    profile=profile,
                )
                classified_unlabeled.append(
                    (
                        tbl.source_plan_year,
                        tbl.source_supplement,
                        tbl.page,
                        fiscal_year,
                        resolved_kind,
                    )
                )

            # Requirement 3: compare every "Ergebnis" (printed or resolved `result`) against
            # released annual accounts' single accounts, and record uncompared non-total lines.
            accounts_year = accounts_by_year.get(fiscal_year, {})
            diff_line_codes: set[str] = set()
            if accounts_year and (resolved_kind == "result" or first.printed_kind == "result"):
                if resolved_kind == "result":
                    for cell in col_cells:
                        if cell.is_total:
                            continue
                        spec = profile.catalogue_by_code.get(cell.line_code)
                        if spec is None or spec.account is None:
                            uncompared_by_key.setdefault(
                                (fiscal_year, cell.line_code),
                                TaxOverviewUncomparedLine(
                                    fiscal_year=fiscal_year,
                                    line_code=cell.line_code,
                                    account=None,
                                    reason="no_single_account",
                                ),
                            )
                        elif spec.account not in accounts_year:
                            uncompared_by_key.setdefault(
                                (fiscal_year, cell.line_code),
                                TaxOverviewUncomparedLine(
                                    fiscal_year=fiscal_year,
                                    line_code=cell.line_code,
                                    account=spec.account,
                                    reason="missing_in_accounts",
                                ),
                            )

                _checked, diffs = _compare_column_against_accounts(
                    col_cells, accounts_year, profile=profile
                )
                for cell, acct in diffs:
                    accounts_eur = _round_cents_half_away_from_zero(acct.amount_cents)
                    diff_line_codes.add(cell.line_code)
                    diff_idx = len(accounts_diffs)
                    accounts_diffs.append(
                        TaxOverviewAccountsDiff(
                            fiscal_year=fiscal_year,
                            source_plan_year=tbl.source_plan_year,
                            source_supplement=tbl.source_supplement,
                            document_sha256=tbl.document_sha256,
                            page=tbl.page,
                            line_code=cell.line_code,
                            account=acct.item_no,
                            printed_eur=cell.amount_eur,
                            accounts_eur=accounts_eur,
                            accounts_cents=acct.amount_cents,
                            diff_eur=cell.amount_eur - accounts_eur,
                            overridden=False,
                        )
                    )
                    cell_corr = cell_corr_by_key.get((*tkey, fiscal_year, cell.line_code))
                    if cell_corr is not None:
                        if cell_corr.accounts_eur != accounts_eur:
                            msg = (
                                f"[[tax_overview_cell]] accounts_eur mismatch "
                                f"({cell_corr.describe()}): expected {cell_corr.accounts_eur}, "
                                f"annual accounts report {accounts_eur}"
                            )
                            raise CorrectionsError(msg)
                        cell_corr_record_by_diff_idx[diff_idx] = len(correction_records)
                        correction_records.append(
                            TaxOverviewCorrectionRecord(
                                kind="accounts_diff",
                                fiscal_year=fiscal_year,
                                source_plan_year=tbl.source_plan_year,
                                source_supplement=tbl.source_supplement,
                                document_sha256=tbl.document_sha256,
                                page=tbl.page,
                                printed_head=first.raw_kind,
                                resolved_kind=resolved_kind,
                                line_code=cell.line_code,
                                printed_eur=cell.amount_eur,
                                accounts_eur=accounts_eur,
                                note=cell_corr.note,
                                note_en=cell_corr.note_en,
                                reason=cell_corr.reason,
                            )
                        )
                    if resolved_kind == "result":
                        spec = profile.catalogue_by_code[cell.line_code]
                        acct_row = ReleasedTaxOverviewRow(
                            ars=ars,
                            line_code=cell.line_code,
                            section=spec.section,
                            is_total=False,
                            label=spec.label_de,
                            fiscal_year=fiscal_year,
                            kind="result",
                            amount_eur=accounts_eur,
                            precision_eur=1,
                            source_kind="annual_accounts",
                            source_plan_year=fiscal_year,
                            source_supplement=None,
                            document_sha256=acct.document_sha256,
                            page=acct.page,
                            selected=False,
                            footnote=None,
                        )
                        fb_key = (cell.line_code, fiscal_year)
                        if fb_key not in accounts_fallback_by_key:
                            accounts_fallback_by_key[fb_key] = (acct_row, [], [])
                        accounts_fallback_by_key[fb_key][1].append(diff_idx)
                        if cell_corr is None:
                            accounts_fallback_by_key[fb_key][2].append(
                                (tbl, cell, accounts_eur, first.raw_kind)
                            )

            for cell in col_cells:
                pk = (
                    cell.line_code,
                    fiscal_year,
                    tbl.document_sha256,
                    tbl.page,
                    resolved_kind,
                )
                if pk in seen_pk:
                    continue
                seen_pk.add(pk)
                spec = profile.catalogue_by_code.get(cell.line_code)
                canonical_label = spec.label_de if spec is not None else cell.label
                row_differs = resolved_kind == "result" and (
                    cell.line_code in diff_line_codes or (cell.is_total and bool(diff_line_codes))
                )
                candidates[(cell.line_code, fiscal_year)].append(
                    (
                        ReleasedTaxOverviewRow(
                            ars=ars,
                            line_code=cell.line_code,
                            section=cell.section,
                            is_total=cell.is_total,
                            label=canonical_label,
                            fiscal_year=fiscal_year,
                            kind=resolved_kind,
                            amount_eur=cell.amount_eur,
                            precision_eur=tbl.unit_eur,
                            source_kind=tbl.source_kind,
                            source_plan_year=tbl.source_plan_year,
                            source_supplement=tbl.source_supplement,
                            document_sha256=tbl.document_sha256,
                            page=tbl.page,
                            selected=False,
                            footnote=footnote_text,
                        ),
                        row_differs,
                    )
                )

    # Requirement 2 & 3 selection: per (line_code, fiscal_year), choose the newest overview
    # `result` first; only if THAT newest overview `result` itself disagrees with released
    # annual accounts beyond rounding do annual accounts (`precision_eur=1`) take precedence.
    # If no `result` exists, choose the newest `plan`. All other observations stay selected=False.
    released_rows: list[ReleasedTaxOverviewRow] = []
    for (line_code, fiscal_year), obs_list in sorted(
        candidates.items(),
        key=lambda item: (profile.catalogue_order.get(item[0][0], 999), item[0][0], item[0][1]),
    ):
        results = [(row, differs) for row, differs in obs_list if row.kind == "result"]
        final_obs = list(obs_list)
        if results:
            newest_result, newest_differs = max(
                results,
                key=lambda item: _source_recency_key(
                    item[0].source_plan_year,
                    item[0].source_supplement,
                    item[0].source_kind,
                    item[0].document_sha256,
                ),
            )
            fb = accounts_fallback_by_key.get((line_code, fiscal_year))
            if newest_differs and fb is not None:
                acct_row, diff_indices, auto_note_entries = fb
                winner = acct_row
                final_obs.append((acct_row, False))
                for idx in diff_indices:
                    old = accounts_diffs[idx]
                    accounts_diffs[idx] = TaxOverviewAccountsDiff(
                        fiscal_year=old.fiscal_year,
                        source_plan_year=old.source_plan_year,
                        source_supplement=old.source_supplement,
                        document_sha256=old.document_sha256,
                        page=old.page,
                        line_code=old.line_code,
                        account=old.account,
                        printed_eur=old.printed_eur,
                        accounts_eur=old.accounts_eur,
                        accounts_cents=old.accounts_cents,
                        diff_eur=old.diff_eur,
                        overridden=True,
                    )
                    corr_idx = cell_corr_record_by_diff_idx.get(idx)
                    if corr_idx is not None:
                        rec_old = correction_records[corr_idx]
                        correction_records[corr_idx] = TaxOverviewCorrectionRecord(
                            kind="accounts_override",
                            fiscal_year=rec_old.fiscal_year,
                            source_plan_year=rec_old.source_plan_year,
                            source_supplement=rec_old.source_supplement,
                            document_sha256=rec_old.document_sha256,
                            page=rec_old.page,
                            printed_head=rec_old.printed_head,
                            resolved_kind=rec_old.resolved_kind,
                            line_code=rec_old.line_code,
                            printed_eur=rec_old.printed_eur,
                            accounts_eur=rec_old.accounts_eur,
                            note=rec_old.note,
                            note_en=rec_old.note_en,
                            reason=rec_old.reason,
                        )
                for tbl_ref, cell_ref, accounts_eur, raw_head in auto_note_entries:
                    spec = profile.catalogue_by_code[cell_ref.line_code]
                    supp_de = (
                        f" ({tbl_ref.source_supplement}. Nachtrag {tbl_ref.source_plan_year})"
                        if tbl_ref.source_supplement is not None
                        else f" (Haushaltsplan {tbl_ref.source_plan_year})"
                    )
                    supp_en = (
                        f" (supplement {tbl_ref.source_supplement} to plan {tbl_ref.source_plan_year})"
                        if tbl_ref.source_supplement is not None
                        else f" (budget plan {tbl_ref.source_plan_year})"
                    )
                    correction_records.append(
                        TaxOverviewCorrectionRecord(
                            kind="accounts_override",
                            fiscal_year=fiscal_year,
                            source_plan_year=tbl_ref.source_plan_year,
                            source_supplement=tbl_ref.source_supplement,
                            document_sha256=tbl_ref.document_sha256,
                            page=tbl_ref.page,
                            printed_head=raw_head,
                            resolved_kind="result",
                            line_code=cell_ref.line_code,
                            printed_eur=cell_ref.amount_eur,
                            accounts_eur=accounts_eur,
                            note=(
                                f"Die Vorberichts-Übersicht{supp_de} druckt auf Seite "
                                f"{tbl_ref.page} für {spec.label_de} {fiscal_year} "
                                f"{cell_ref.amount_eur:,} EUR; der Jahresabschluss {fiscal_year} "
                                f"weist {accounts_eur:,} EUR aus (Jahresabschluss hat Vorrang)."
                            ).replace(",", "."),
                            note_en=(
                                f"The preliminary-report overview{supp_en} prints "
                                f"€{cell_ref.amount_eur:,} for {spec.label_en} ({fiscal_year}) on "
                                f"page {tbl_ref.page}; annual accounts {fiscal_year} report "
                                f"€{accounts_eur:,} (annual accounts take precedence)."
                            ),
                            reason=(
                                f"Printed {cell_ref.amount_eur} EUR differs from annual accounts "
                                f"{fiscal_year} ({accounts_eur} EUR) by more than 1,000 EUR rounding."
                            ),
                        )
                    )
            else:
                winner = newest_result
        else:
            winner = max(
                (row for row, _ in obs_list),
                key=lambda r: _source_recency_key(
                    r.source_plan_year, r.source_supplement, r.source_kind, r.document_sha256
                ),
            )

        winner_key = (winner.document_sha256, winner.page, winner.kind)
        for row, _ in final_obs:
            is_winner = (row.document_sha256, row.page, row.kind) == winner_key
            released_rows.append(
                ReleasedTaxOverviewRow(
                    ars=row.ars,
                    line_code=row.line_code,
                    section=row.section,
                    is_total=row.is_total,
                    label=row.label,
                    fiscal_year=row.fiscal_year,
                    kind=row.kind,
                    amount_eur=row.amount_eur,
                    precision_eur=row.precision_eur,
                    source_kind=row.source_kind,
                    source_plan_year=row.source_plan_year,
                    source_supplement=row.source_supplement,
                    document_sha256=row.document_sha256,
                    page=row.page,
                    selected=is_winner,
                    footnote=row.footnote,
                )
            )

    # M4 & L4: whenever annual accounts overrode one or more non-total lines in a fiscal year,
    # recompute the affected section totals (summe_allgemeine_deckungsmittel / summe_umlagen)
    # and balance (differenz) from the selected non-total lines so selected totals stay
    # self-consistent while keeping the original misprinted totals with selected=False.
    # Recomputed totals are marked as source_kind="calculated" (document_sha256=None, page=None)
    # and cite every distinct source document and page contributing to them.
    overridden_sections_by_year: dict[int, set[str]] = defaultdict(set)
    selected_non_total_sums: dict[tuple[int, str], int] = defaultdict(int)
    selected_sources_by_year_section: dict[tuple[int, str], set[TaxOverviewSourceRef]] = (
        defaultdict(set)
    )
    for r in released_rows:
        if not r.selected or r.is_total:
            continue
        selected_non_total_sums[(r.fiscal_year, r.section)] += r.amount_eur
        if r.document_sha256 is not None and r.page is not None:
            selected_sources_by_year_section[(r.fiscal_year, r.section)].add(
                TaxOverviewSourceRef(
                    source_kind=r.source_kind,
                    source_plan_year=r.source_plan_year,
                    source_supplement=r.source_supplement,
                    document_sha256=r.document_sha256,
                    page=r.page,
                )
            )
        if r.source_kind == "annual_accounts":
            overridden_sections_by_year[r.fiscal_year].add(r.section)

    def _sorted_source_refs(refs: set[TaxOverviewSourceRef]) -> tuple[TaxOverviewSourceRef, ...]:
        return tuple(
            sorted(
                refs,
                key=lambda s: (
                    s.source_kind,
                    s.source_plan_year,
                    s.source_supplement or 0,
                    s.document_sha256,
                    s.page,
                ),
            )
        )

    if overridden_sections_by_year:
        updated_rows: list[ReleasedTaxOverviewRow] = []
        total_codes_recomputed: set[tuple[int, str]] = set()
        for fy, sections in overridden_sections_by_year.items():
            if "revenue" in sections:
                total_codes_recomputed.add((fy, profile.tax_overview_form.revenue_total_code))
            if "levy" in sections:
                total_codes_recomputed.add((fy, profile.tax_overview_form.levy_total_code))
            total_codes_recomputed.add((fy, profile.tax_overview_form.balance_code))

        existing_total_by_key: dict[tuple[int, str], ReleasedTaxOverviewRow] = {}
        for r in released_rows:
            if (r.fiscal_year, r.line_code) in total_codes_recomputed and r.selected:
                existing_total_by_key[(r.fiscal_year, r.line_code)] = r
                updated_rows.append(
                    ReleasedTaxOverviewRow(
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
                        selected=False,
                        footnote=r.footnote,
                        calculated_sources=r.calculated_sources,
                    )
                )
            else:
                updated_rows.append(r)

        selected_section_total: dict[tuple[int, str], int] = {}
        for r in updated_rows:
            if r.selected and r.is_total and r.section in ("revenue", "levy"):
                selected_section_total[(r.fiscal_year, r.section)] = r.amount_eur

        for fy, sections in sorted(overridden_sections_by_year.items()):
            for sec, total_code in (
                ("revenue", profile.tax_overview_form.revenue_total_code),
                ("levy", profile.tax_overview_form.levy_total_code),
            ):
                if sec in sections and (fy, total_code) in existing_total_by_key:
                    recomputed_sum = selected_non_total_sums[(fy, sec)]
                    selected_section_total[(fy, sec)] = recomputed_sum
                    orig = existing_total_by_key[(fy, total_code)]
                    sec_sources = _sorted_source_refs(selected_sources_by_year_section[(fy, sec)])
                    updated_rows.append(
                        ReleasedTaxOverviewRow(
                            ars=orig.ars,
                            line_code=orig.line_code,
                            section=orig.section,
                            is_total=True,
                            label=orig.label,
                            fiscal_year=fy,
                            kind="result",
                            amount_eur=recomputed_sum,
                            precision_eur=1,
                            source_kind="calculated",
                            source_plan_year=fy,
                            source_supplement=None,
                            document_sha256=None,
                            page=None,
                            selected=True,
                            footnote=None,
                            calculated_sources=sec_sources,
                        )
                    )
            if (fy, profile.tax_overview_form.balance_code) in existing_total_by_key:
                rev_tot = selected_section_total.get(
                    (fy, "revenue"), selected_non_total_sums.get((fy, "revenue"), 0)
                )
                lev_tot = selected_section_total.get(
                    (fy, "levy"), selected_non_total_sums.get((fy, "levy"), 0)
                )
                orig = existing_total_by_key[(fy, profile.tax_overview_form.balance_code)]
                diff_sources = _sorted_source_refs(
                    selected_sources_by_year_section[(fy, "revenue")]
                    | selected_sources_by_year_section[(fy, "levy")]
                )
                updated_rows.append(
                    ReleasedTaxOverviewRow(
                        ars=orig.ars,
                        line_code=orig.line_code,
                        section=orig.section,
                        is_total=True,
                        label=orig.label,
                        fiscal_year=fy,
                        kind="result",
                        amount_eur=rev_tot - lev_tot,
                        precision_eur=1,
                        source_kind="calculated",
                        source_plan_year=fy,
                        source_supplement=None,
                        document_sha256=None,
                        page=None,
                        selected=True,
                        footnote=None,
                        calculated_sources=diff_sources,
                    )
                )
        released_rows = updated_rows

    released_rows.sort(
        key=lambda r: (
            profile.catalogue_order.get(r.line_code, 999),
            r.line_code,
            r.fiscal_year,
            not r.selected,
            -r.source_plan_year,
            -(r.source_supplement or 0),
            r.document_sha256 or "",
            r.page or 0,
            r.kind,
        )
    )
    correction_records.sort(
        key=lambda c: (
            c.fiscal_year,
            c.source_plan_year,
            c.source_supplement or 0,
            c.page,
            c.kind,
            c.line_code or "",
        )
    )
    accounts_diffs.sort(
        key=lambda d: (
            d.fiscal_year,
            d.source_plan_year,
            d.source_supplement or 0,
            d.page,
            profile.catalogue_order.get(d.line_code, 999),
            d.line_code,
        )
    )
    uncompared_sorted = tuple(
        sorted(
            uncompared_by_key.values(),
            key=lambda u: (
                u.fiscal_year,
                profile.catalogue_order.get(u.line_code, 999),
                u.line_code,
            ),
        )
    )

    return TaxOverviewReconciliation(
        rows=tuple(released_rows),
        corrections=tuple(correction_records),
        accounts_diffs=tuple(accounts_diffs),
        skipped_tables=tuple(skipped_tables),
        unapplied_corrections=tuple(unapplied_corrections),
        uncompared_lines=uncompared_sorted,
        classified_unlabeled=tuple(classified_unlabeled),
    )
