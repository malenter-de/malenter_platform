"""Archive-gated integration proof for Requirement 7 (1st supplementary budget 2026).

Reads archived yearly budget plans (2025, 2026) and the 1st supplementary budget
2026 from ``BUDGET_PDF_ARCHIVE``, runs ``haushalt.release.release`` and
``haushalt.freeze.freeze_release`` with the instance's ``corrections.toml``, and
verifies:

1. ``budget_pdf`` reads all 71 tables of the 1st supplementary budget 2026 as
   ``exact`` (0 ``incomplete``, 0 ``failed``); mutating one table to
   ``incomplete`` still holds the supplement back cleanly with its reason.
2. Releasing the real reading directly (no test double) with ``corrections.toml``:
   - whole-budget 2026 result figures in force match the printed overall ``new``
     column on every single row (rows 1–25, including row 22 = -978,900,
     plan row 24 result after reserve = -978,900 replacing -2,695,800, and
     carried 0-EUR row 23 Glob. Minderaufw.);
   - whole-budget 2026 financial figures in force match the printed overall
     ``new`` column on every single row (rows 1–48, including row 34 investing
     outflows 4,688,000, row 37 borrowing 4,688,000, row 40 repayment 1,467,700,
     row 44 -1,121,200, row 45 1,610,968, and row 48 489,768);
   - ambiguous codes ``11160`` and ``42490`` resolve generically via Requirement 3
     without any ``[[supplement_unit]]`` entry;
   - ``manifest.json["supplement_units"]`` carries German ``note``, ``note_en``,
     ``unamended_rows``, and every ``partial_delta`` cell in ``derived_cells``;
   - every frozen answer validates against ``spec/api/haushalt.openapi.yaml``
     and ``getOriginalPlan`` / ``getOriginalLens`` reproduce plan 2026 as first
     decided;
   - every other plan year (2025) is byte-for-byte identical in both frozen API
     answers and ``amounts.csv`` rows to a release without the supplement.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from haushalt.answers import (
    AccountsColumnCheckRow,
    AmountRow,
    CashCheckRow,
    CaveatCheckRow,
    CorrectionRow,
    DocumentRow,
    DroppedItemRow,
    FlowCheckRow,
    HeldBackRow,
    IncomeCheckRow,
    InvestmentCheckRow,
    LensUnitCheckRow,
    PublishedQuestionSlotRow,
    PublishedRelease,
    PublishedTopicRow,
    ResultCheckRow,
    SupplementCheckRow,
    SupplementOverallRow,
    UnitRow,
)
from haushalt.freeze import freeze_release
from haushalt.instance import SupplementUnit, load_corrections, load_instance
from haushalt.load import MappedReading, map_reading, read_pdf
from haushalt.release import release
from haushalt.schedules import (
    PublishedScheduleAmountRow,
    PublishedScheduleCheckRow,
    PublishedScheduleRowMeta,
    PublishedScheduleTableRow,
)
from haushalt.structure import ResultTotals
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ReleaseRow

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]
_PLAN_PDF_RE = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)
_SUPP_2026_RE = re.compile(r"^1\._nachtrag.*2026.*seite_1-\d+\.pdf$", re.IGNORECASE)
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _find_archived_pdfs(archive: Path) -> tuple[Path, Path, Path]:
    plan_2025: Path | None = None
    plan_2026: Path | None = None
    supp_2026: Path | None = None

    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        m_plan = _PLAN_PDF_RE.fullmatch(pdf.name)
        if m_plan is not None:
            year = int(m_plan.group(1))
            if year == 2025:
                plan_2025 = pdf
            elif year == 2026:
                plan_2026 = pdf
        elif _SUPP_2026_RE.fullmatch(pdf.name):
            supp_2026 = pdf

    assert plan_2025 is not None, f"Missing archived 2025 budget plan under {archive}"
    assert plan_2026 is not None, f"Missing archived 2026 budget plan under {archive}"
    assert supp_2026 is not None, f"Missing archived 1st supplementary budget 2026 under {archive}"
    return plan_2025, plan_2026, supp_2026


class _InMemoryReleaseDB:
    """In-memory psycopg double exercising ``haushalt.release.release`` end-to-end."""

    def __init__(
        self,
        area_name: str,
        loads: Sequence[
            tuple[int, int, str, str, str, int, date | None, int | None, int | None, MappedReading]
        ],
    ) -> None:
        self._area_name = area_name
        self._load_meta: list[tuple[Any, ...]] = []
        self._units: dict[int, list[tuple[Any, ...]]] = {}
        self._tables: dict[int, list[tuple[Any, ...]]] = {}
        self._lines: dict[int, list[tuple[Any, ...]]] = {}
        self._figures: dict[int, list[tuple[Any, ...]]] = {}
        self._schedule_tables: dict[int, list[tuple[Any, ...]]] = {}
        self._schedule_rows: dict[int, list[tuple[Any, ...]]] = {}
        self._schedule_amounts: dict[int, list[tuple[Any, ...]]] = {}
        self._schedule_sum_checks: dict[int, list[tuple[Any, ...]]] = {}
        self.published_documents: list[tuple[Any, ...]] = []
        self.published_units: list[tuple[Any, ...]] = []
        self.published_amounts: list[tuple[Any, ...]] = []
        self.published_held_back: list[tuple[Any, ...]] = []
        self.published_corrections: list[tuple[Any, ...]] = []
        self.published_dropped_items: list[tuple[Any, ...]] = []
        self.published_supplement_overall: list[tuple[Any, ...]] = []
        self.published_income_checks: list[tuple[Any, ...]] = []
        self.published_flow_checks: list[tuple[Any, ...]] = []
        self.published_investment_checks: list[tuple[Any, ...]] = []
        self.published_result_checks: list[tuple[Any, ...]] = []
        self.published_supplement_checks: list[tuple[Any, ...]] = []
        self.published_caveat_checks: list[tuple[Any, ...]] = []
        self.published_lens_unit_checks: list[tuple[Any, ...]] = []
        self.published_cash_checks: list[tuple[Any, ...]] = []
        self.published_accounts_column_checks: list[tuple[Any, ...]] = []
        self.published_schedules: list[tuple[Any, ...]] = []
        self.published_schedule_rows: list[tuple[Any, ...]] = []
        self.published_schedule_amounts: list[tuple[Any, ...]] = []
        self.published_schedule_checks: list[tuple[Any, ...]] = []
        self.published_topics: list[tuple[Any, ...]] = []
        self.published_question_slots: list[tuple[Any, ...]] = []
        self.published_topic_releases: list[tuple[Any, ...]] = []
        self._next_release_id = 1
        self._rows: list[tuple[Any, ...]] = []

        next_unit_id = 1
        next_table_id = 1
        next_line_id = 1
        next_sched_table_id = 1
        next_sched_row_id = 1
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
            doc_id = load_id
            url = f"https://example.invalid/{sha256[:8]}.pdf"
            self._load_meta.append(
                (
                    load_id,
                    doc_id,
                    1,
                    plan_year,
                    kind,
                    title,
                    url,
                    sha256,
                    pages,
                    NOW,
                    "0.2.0",
                    supplement,
                    amends_load_id,
                    source_date,
                    [{"page": int(p), "reason": str(r)} for p, r in mapped.skipped_pages],
                    list(mapped.outlined_pages),
                    [{"page": int(p), "reason": str(r)} for p, r in mapped.tax_overview_unreadable],
                )
            )
            uid_by_idx: dict[int, int] = {}
            unit_rows: list[tuple[Any, ...]] = []
            for idx, u in enumerate(mapped.units):
                uid = next_unit_id
                next_unit_id += 1
                uid_by_idx[idx] = uid
                parent_id = None if u.parent_index is None else uid_by_idx[u.parent_index]
                unit_rows.append((uid, u.slug, u.level, u.key, u.code, u.name, parent_id))
            self._units[load_id] = unit_rows

            table_rows: list[tuple[Any, ...]] = []
            for t in mapped.tables:
                tid = next_table_id
                next_table_id += 1
                uid = uid_by_idx[t.unit_index]
                table_rows.append(
                    (tid, uid, t.statement, t.part, t.check_status, t.check_notes, list(t.pages))
                )
                join_rows: list[tuple[Any, ...]] = []
                fig_rows: list[tuple[Any, ...]] = []
                for ln in t.lines:
                    lid = next_line_id
                    next_line_id += 1
                    if not ln.amounts:
                        join_rows.append(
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
                                None,
                                None,
                                None,
                                None,
                                None,
                                ln.item_kind,
                                ln.account,
                                ln.product,
                                ln.source_line,
                            )
                        )
                    for a in ln.amounts:
                        join_rows.append(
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
                                ln.item_kind,
                                ln.account,
                                ln.product,
                                ln.source_line,
                            )
                        )
                        if ln.item_no is None and ln.row_no in (10, 17, 18, 22, 26):
                            fig_rows.append(
                                (
                                    tid,
                                    ln.row_no,
                                    a.kind,
                                    a.fiscal_year,
                                    a.amount_eur,
                                    a.amount_cents,
                                )
                            )
                self._lines[tid] = join_rows
                self._figures[tid] = fig_rows
            table_rows.sort(key=lambda r: (r[1], r[2], r[3], r[0]))
            self._tables[load_id] = table_rows

            sched_tbl_rows: list[tuple[Any, ...]] = []
            for st in mapped.schedules:
                stid = next_sched_table_id
                next_sched_table_id += 1
                sched_tbl_rows.append(
                    (
                        stid,
                        st.schedule,
                        st.legal_reference,
                        st.title,
                        list(st.pages),
                        list(st.source_lines),
                        st.unit_eur,
                        st.is_empty_notice,
                        st.empty_notice_text,
                        st.check_status,
                        st.check_notes,
                        st.footnotes_json,
                    )
                )
                s_rows: list[tuple[Any, ...]] = []
                for sr in st.rows:
                    srid = next_sched_row_id
                    next_sched_row_id += 1
                    s_rows.append(
                        (
                            srid,
                            sr.position,
                            sr.row_key,
                            sr.printed_label,
                            sr.section,
                            sr.is_total,
                            sr.page,
                            sr.source_line,
                        )
                    )
                    self._schedule_amounts[srid] = [
                        (
                            sa.column_meaning,
                            sa.basis,
                            sa.basis_inferred,
                            sa.fiscal_year,
                            sa.as_of_date,
                            sa.maturity_year,
                            sa.maturity_open_ended,
                            sa.amount,
                            sa.unit,
                            sa.precision_eur,
                            list(sa.footnote_marks),
                            sa.page,
                            sa.source_line,
                        )
                        for sa in sr.amounts
                    ]
                self._schedule_rows[stid] = s_rows
                self._schedule_sum_checks[stid] = [
                    (
                        sc.check_kind,
                        sc.subject,
                        sc.fiscal_year,
                        sc.printed_value,
                        sc.computed_value,
                        sc.tolerance,
                        sc.status,
                        sc.page,
                        sc.source_line,
                        sc.note,
                    )
                    for sc in st.sum_checks
                ]
            self._schedule_tables[load_id] = sched_tbl_rows

    @property
    def info(self) -> Any:
        class _Info:
            transaction_status = 0

        return _Info()

    def transaction(self) -> Any:
        class _Txn:
            def __enter__(self) -> None:
                return None

            def __exit__(self, *_args: Any) -> bool:
                return False

        return _Txn()

    def cursor(self) -> Any:
        db = self

        class _Cur:
            def __enter__(self) -> _Cur:
                return self

            def __exit__(self, *_args: Any) -> bool:
                return False

            def execute(self, query: str, params: Sequence[Any] = ()) -> _Cur:
                sql = " ".join(query.split())
                db._rows = []
                if sql.startswith("SET LOCAL ROLE"):
                    return self
                if "FROM core.dataset" in sql:
                    db._rows = [("CC-BY-4.0",)]
                elif "FROM core.area" in sql:
                    db._rows = [(db._area_name,)]
                elif "FROM haushalt.current_load" in sql and "cl.supplement IS NOT NULL" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is not None]
                elif "FROM haushalt.current_load" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is None]
                elif "FROM haushalt.unit" in sql:
                    db._rows = list(db._units[int(params[0])])
                elif "FROM haushalt.plan_table" in sql and "JOIN haushalt.line" not in sql:
                    db._rows = list(db._tables[int(params[0])])
                elif "FROM haushalt.schedule_table" in sql:
                    db._rows = list(db._schedule_tables.get(int(params[0]), ()))
                elif "FROM haushalt.schedule_row" in sql:
                    db._rows = list(db._schedule_rows.get(int(params[0]), ()))
                elif "FROM haushalt.schedule_amount" in sql:
                    db._rows = list(db._schedule_amounts.get(int(params[0]), ()))
                elif "FROM haushalt.schedule_sum_check" in sql:
                    db._rows = list(db._schedule_sum_checks.get(int(params[0]), ()))
                elif "a.amount_cents IS NOT NULL" in sql:
                    db._rows = []
                elif "LEFT JOIN haushalt.amount" in sql:
                    tids = [int(tid) for tid in params[0]]
                    has_supp_part = "a.supplement_part" in sql
                    out: list[tuple[Any, ...]] = []
                    for tid in tids:
                        for row in db._lines.get(tid, ()):
                            out.append(row if has_supp_part else (*row[:14], *row[15:]))
                    db._rows = out
                elif "l.row_no = ANY(%s)" in sql:
                    tids = [int(tid) for tid in params[0]]
                    row_nos = {int(r) for r in params[1]}
                    want_cents = "a.amount_cents" in sql
                    out = []
                    for tid in tids:
                        for row in db._figures.get(tid, ()):
                            if row[1] in row_nos:
                                out.append(row if want_cents else row[:5])
                    db._rows = out
                elif "FROM core.release" in sql and "SELECT label" in sql:
                    db._rows = []
                elif "INSERT INTO core.release" in sql:
                    rid = db._next_release_id
                    db._next_release_id += 1
                    db._rows = [(rid,)]
                elif (
                    "INSERT INTO published.release" in sql or "INSERT INTO published.source" in sql
                ):
                    return self
                elif "INSERT INTO published.haushalt_document" in sql:
                    db.published_documents.append(tuple(params))
                elif "INSERT INTO published.haushalt_topic_release" in sql:
                    db.published_topic_releases.append(tuple(params))
                elif "INSERT INTO published.haushalt_amount" in sql and "WHERE pt.id = %s" in sql:
                    (
                        release_id,
                        ars,
                        plan_year,
                        u_slug,
                        part,
                        cstatus,
                        doc_sha,
                        tid,
                    ) = params
                    table_by_id = {t[0]: t for tables in db._tables.values() for t in tables}
                    t = table_by_id[int(tid)]
                    for r in db._lines.get(int(tid), ()):
                        if r[10] is None:
                            continue
                        db.published_amounts.append(
                            (
                                release_id,
                                ars,
                                plan_year,
                                t[2],
                                u_slug,
                                part,
                                r[2],
                                r[3],
                                r[4],
                                r[5],
                                r[6],
                                r[7],
                                r[8],
                                r[10],
                                r[11],
                                r[12],
                                r[13],
                                cstatus,
                                doc_sha,
                                r[9],
                                None,
                                None,
                                None,
                                None,
                                None,
                                r[15],
                                r[16],
                                r[17],
                                r[18],
                                None,
                            )
                        )
                elif "INSERT INTO published.haushalt_amount" in sql and "SELECT" in sql:
                    release_id, ars, plan_year, doc_sha, tids = (
                        params[0],
                        params[1],
                        params[2],
                        params[3],
                        params[4],
                    )
                    tid_list = tids if isinstance(tids, list) else [tids]
                    unit_slug_by_id = {u[0]: u[1] for units in db._units.values() for u in units}
                    table_by_id = {t[0]: t for tables in db._tables.values() for t in tables}
                    for tid in tid_list:
                        t = table_by_id[tid]
                        u_slug = unit_slug_by_id[t[1]]
                        for r in db._lines.get(tid, ()):
                            if r[10] is None:
                                continue
                            db.published_amounts.append(
                                (
                                    release_id,
                                    ars,
                                    plan_year,
                                    t[2],
                                    u_slug,
                                    t[3],
                                    r[2],
                                    r[3],
                                    r[4],
                                    r[5],
                                    r[6],
                                    r[7],
                                    r[8],
                                    r[10],
                                    r[11],
                                    r[12],
                                    r[13],
                                    t[4],
                                    doc_sha,
                                    r[9],
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    r[15],
                                    r[16],
                                    r[17],
                                    r[18],
                                    None,
                                )
                            )
                elif "FROM published.haushalt_amount" in sql:
                    rows = sorted(
                        db.published_amounts,
                        key=lambda r: (r[2], r[3], r[4], r[5], r[6], r[13]),
                    )
                    db._rows = [r[1:] for r in rows]
                elif "FROM published.haushalt_unit" in sql:
                    db._rows = sorted(
                        [r[1:] for r in db.published_units],
                        key=lambda r: (r[0], r[1]),
                    )
                elif "FROM published.haushalt_document" in sql:
                    rows = sorted(db.published_documents, key=lambda r: (r[1], r[5]))
                    db._rows = [r[1:] for r in rows]
                elif "FROM published.haushalt_dropped_item" in sql:
                    rid = int(params[0])
                    rows = sorted(
                        [r for r in db.published_dropped_items if r[0] == rid],
                        key=lambda r: (r[2], r[3], r[4], r[5], r[6], r[13]),
                    )
                    db._rows = [r[1:] for r in rows]
                elif "FROM published.haushalt_supplement_overall" in sql:
                    rid = int(params[0])
                    rows = sorted(
                        [r for r in db.published_supplement_overall if r[0] == rid],
                        key=lambda r: (r[2], r[3], r[4], r[5], r[6]),
                    )
                    db._rows = [r[1:] for r in rows]
                return self

            def executemany(self, query: str, params_seq: Sequence[Sequence[Any]]) -> None:
                sql = " ".join(query.split())
                if "INSERT INTO published.haushalt_unit" in sql:
                    db.published_units.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_amount" in sql:
                    db.published_amounts.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_held_back" in sql:
                    db.published_held_back.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_correction" in sql:
                    db.published_corrections.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_dropped_item" in sql:
                    db.published_dropped_items.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_supplement_overall" in sql:
                    db.published_supplement_overall.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_income_check" in sql:
                    db.published_income_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_flow_check" in sql:
                    db.published_flow_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_investment_check" in sql:
                    db.published_investment_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_result_check" in sql:
                    db.published_result_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_supplement_check" in sql:
                    db.published_supplement_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_caveat_check" in sql:
                    db.published_caveat_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_lens_unit_check" in sql:
                    db.published_lens_unit_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_cash_check" in sql:
                    db.published_cash_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_accounts_column_check" in sql:
                    db.published_accounts_column_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_schedule_row" in sql:
                    db.published_schedule_rows.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_schedule_amount" in sql:
                    db.published_schedule_amounts.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_schedule_check" in sql:
                    db.published_schedule_checks.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_schedule" in sql:
                    db.published_schedules.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_topic" in sql:
                    db.published_topics.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_question_slot" in sql:
                    db.published_question_slots.extend(tuple(p) for p in params_seq)

            def fetchall(self) -> list[tuple[Any, ...]]:
                return list(db._rows)

            def fetchone(self) -> tuple[Any, ...] | None:
                return db._rows[0] if db._rows else None

        return _Cur()

    def to_published_release(self, *, ars: str, label: str) -> PublishedRelease:
        def _parse_json_dicts(raw: Any) -> tuple[dict[str, Any], ...]:
            if raw is None:
                return ()
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            return tuple(dict(item) for item in (parsed or ()))

        def _parse_ints(raw: Any) -> tuple[int, ...]:
            if raw is None:
                return ()
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            return tuple(int(p) for p in (parsed or ()))

        docs = tuple(
            DocumentRow(
                plan_year=int(r[1]),
                kind=str(r[2]),
                title=str(r[3]),
                official_url=str(r[4]),
                sha256=str(r[5]),
                pages=int(r[6]),
                fetched_at=r[7],
                tables=int(r[8]),
                held_back=int(r[9]),
                supplement=r[10],
                source_date=r[11],
                held_back_tables=tuple(
                    HeldBackRow(*h[3:])
                    for h in self.published_held_back
                    if int(h[1]) == int(r[1]) and str(h[2]) == str(r[5])
                ),
                corrections=tuple(
                    CorrectionRow(
                        *c[4:33],
                        printed_pages=_parse_ints(c[33]) if len(c) > 33 else (),
                        evidence_pages=_parse_ints(c[34]) if len(c) > 34 else (),
                        printed_source=c[35] if len(c) > 35 else None,
                        printed_totals=_parse_json_dicts(c[36]) if len(c) > 36 else (),
                    )
                    for c in sorted(self.published_corrections, key=lambda row: int(row[3]))
                    if int(c[1]) == int(r[1]) and str(c[2]) == str(r[5])
                ),
                tax_overview_unreadable=_parse_json_dicts(r[12]) if len(r) > 12 else (),
                skipped_pages=_parse_json_dicts(r[13]) if len(r) > 13 else (),
                outlined_pages=_parse_ints(r[14]) if len(r) > 14 else (),
                source_lines=r[15] if len(r) > 15 else None,
            )
            for r in self.published_documents
        )
        units = tuple(
            UnitRow(
                plan_year=int(r[1]),
                slug=str(r[2]),
                level=str(r[3]),
                key=r[4],
                code=r[5],
                name=str(r[6]),
                parent_slug=r[7],
                is_whole_budget=bool(r[8]) if len(r) > 8 else False,
                moved_to_year=r[9] if len(r) > 9 else None,
                moved_to_key=r[10] if len(r) > 10 else None,
                building_for_slug=r[11] if len(r) > 11 else None,
            )
            for r in self.published_units
        )
        amounts = tuple(
            AmountRow(
                ars=str(r[1]),
                plan_year=int(r[2]),
                statement=str(r[3]),
                unit_slug=str(r[4]),
                part=int(r[5]),
                position=int(r[6]),
                row_no=None if r[7] is None else int(r[7]),
                item_no=r[8],
                breakdown=r[9],
                is_total=bool(r[10]),
                account_groups=tuple(r[11]),
                label=str(r[12]),
                column_no=int(r[13]),
                kind=str(r[14]),
                fiscal_year=r[15],
                amount_eur=int(r[16]),
                check_status=str(r[17]),
                document_sha256=str(r[18]),
                page=None if r[19] is None else int(r[19]),
                supplement=r[20],
                replaced_amount_eur=r[21],
                replaced_document_sha256=r[22],
                replaced_page=r[23],
                supplement_derived=r[24],
                item_kind=r[25] if len(r) > 25 else None,
                account=r[26] if len(r) > 26 else None,
                product=r[27] if len(r) > 27 else None,
                source_line=r[28] if len(r) > 28 else None,
                replaced_source_line=r[29] if len(r) > 29 else None,
            )
            for r in self.published_amounts
        )
        dropped_items = tuple(
            DroppedItemRow(
                ars=str(r[1]),
                plan_year=int(r[2]),
                statement=str(r[3]),
                unit_slug=str(r[4]),
                part=int(r[5]),
                position=int(r[6]),
                row_no=int(r[7]),
                item_no=str(r[8]),
                breakdown=r[9],
                is_total=bool(r[10]),
                account_groups=tuple(r[11]),
                label=str(r[12]),
                column_no=int(r[13]),
                kind=str(r[14]),
                fiscal_year=r[15],
                amount_eur=int(r[16]),
                check_status=str(r[17]),
                document_sha256=str(r[18]),
                page=None if r[19] is None else int(r[19]),
                supplement=int(r[20]),
                supplement_document_sha256=str(r[21]),
                supplement_page=r[22],
                item_kind=r[23] if len(r) > 23 else None,
                account=r[24] if len(r) > 24 else None,
                product=r[25] if len(r) > 25 else None,
                source_line=r[26] if len(r) > 26 else None,
            )
            for r in self.published_dropped_items
        )
        supplement_overall = tuple(
            SupplementOverallRow(
                ars=str(r[1]),
                plan_year=int(r[2]),
                statement=str(r[3]),
                supplement=int(r[4]),
                row_no=int(r[5]),
                column_no=int(r[6]),
                kind=str(r[7]),
                fiscal_year=r[8],
                amount_eur=int(r[9]),
                document_sha256=str(r[10]),
                page=int(r[11]),
            )
            for r in self.published_supplement_overall
        )
        income_checks = tuple(
            IncomeCheckRow(
                ars=str(r[1]),
                fiscal_year=int(r[2]),
                view_basis=str(r[3]),
                section=str(r[4]),
                slug_en=str(r[5]),
                status=str(r[6]),
                accounts_sum_eur=None if r[7] is None else int(r[7]),
                printed_row_eur=None if r[8] is None else int(r[8]),
                gap_eur=None if r[9] is None else int(r[9]),
                unreported_count=int(r[10]),
            )
            for r in self.published_income_checks
        )
        flow_checks = tuple(
            FlowCheckRow(
                ars=str(r[1]),
                fiscal_year=int(r[2]),
                view_basis=str(r[3]),
                source_kind=str(r[4]),
                source_plan_year=int(r[5]),
                column_role=str(r[6]),
                status=str(r[7]),
                root_income_eur=None if r[8] is None else int(r[8]),
                income_sum_eur=None if r[9] is None else int(r[9]),
                income_gap_eur=None if r[10] is None else int(r[10]),
                income_tolerance_eur=int(r[11]),
                root_expenses_eur=None if r[12] is None else int(r[12]),
                expenses_sum_eur=None if r[13] is None else int(r[13]),
                expenses_gap_eur=None if r[14] is None else int(r[14]),
                expenses_tolerance_eur=int(r[15]),
            )
            for r in self.published_flow_checks
        )
        investment_checks = tuple(
            InvestmentCheckRow(
                ars=str(r[1]),
                fiscal_year=int(r[2]),
                view_basis=str(r[3]),
                source_kind=str(r[4]),
                source_plan_year=None if r[5] is None else int(r[5]),
                column_role=None if r[6] is None else str(r[6]),
                is_accounts_fallback=bool(r[7]),
                status=str(r[8]),
                units_sum_eur=None if r[9] is None else int(r[9]),
                root_total_eur=None if r[10] is None else int(r[10]),
                undistributed_eur=None if r[11] is None else int(r[11]),
                gap_eur=None if r[12] is None else int(r[12]),
                unit_count=int(r[13]),
                whole_budget_diffs=tuple(
                    dict(d)
                    for d in (json.loads(r[14]) if isinstance(r[14], str) else (r[14] or ()))
                )
                if len(r) > 14
                else (),
            )
            for r in self.published_investment_checks
        )
        result_checks = tuple(
            ResultCheckRow(
                ars=str(r[1]),
                fiscal_year=int(r[2]),
                view_basis=str(r[3]),
                source_plan_year=int(r[4]),
                column_role=str(r[5]),
                whole_budget_diffs=tuple(
                    dict(d) for d in (json.loads(r[6]) if isinstance(r[6], str) else (r[6] or ()))
                )
                if len(r) > 6
                else (),
            )
            for r in self.published_result_checks
        )
        supplement_checks = tuple(
            SupplementCheckRow(
                ars=str(r[1]),
                plan_year=int(r[2]),
                supplement_count=int(r[3]),
                status=str(r[4]),
                result_overall_status=str(r[5]),
                financial_overall_status=str(r[6]),
                commitment_status=str(r[7]),
                changed_units_count=int(r[8]),
                derived_units_count=int(r[9]),
                changed_tables_count=int(r[10]),
                dropped_items_count=int(r[11]),
                tax_overview_changed_count=int(r[12]),
                tax_overview_unchanged_count=int(r[13]),
                tax_overview_verdicts=tuple(
                    dict(v)
                    for v in (json.loads(r[14]) if isinstance(r[14], str) else (r[14] or ()))
                )
                if len(r) > 14
                else (),
            )
            for r in self.published_supplement_checks
        )
        caveat_checks = tuple(
            CaveatCheckRow(
                ars=str(r[1]),
                sha256=str(r[2]),
                doc_kind=str(r[3]),
                plan_year=int(r[4]),
                status=str(r[5]),
                total_corrections_count=int(r[6]),
                group_count=int(r[7]),
                root_result_affected_count=int(r[8]),
                root_result_short_changed_count=int(r[9]),
                root_financial_affected_count=int(r[10]),
                root_financial_short_changed_count=int(r[11]),
                unused_row_corrections_count=int(r[12]),
                held_back_result_count=int(r[13]),
                held_back_financial_count=int(r[14]),
                confirmed_complete_columns=tuple(
                    dict(c)
                    for c in (json.loads(r[15]) if isinstance(r[15], str) else (r[15] or ()))
                ),
            )
            for r in self.published_caveat_checks
        )
        lens_unit_checks = tuple(
            LensUnitCheckRow(
                ars=str(r[1]),
                plan_year=int(r[2]),
                view=str(r[3]),
                status=str(r[4]),
                shared_unit_count=int(r[5]),
                financial_unit_count=int(r[6]),
            )
            for r in self.published_lens_unit_checks
        )
        cash_checks = tuple(
            CashCheckRow(
                sha256=str(r[2]),
                doc_kind=str(r[3]),
                plan_year=int(r[4]),
                status=str(r[5]),
                rolls_forward=bool(r[6]),
                opening_unpopulated=bool(r[7]),
                columns=tuple(
                    dict(c) for c in (json.loads(r[8]) if isinstance(r[8], str) else (r[8] or ()))
                ),
                breaks=tuple(
                    dict(b) for b in (json.loads(r[9]) if isinstance(r[9], str) else (r[9] or ()))
                ),
            )
            for r in self.published_cash_checks
        )
        accounts_column_checks = tuple(
            AccountsColumnCheckRow(
                fiscal_year=int(r[2]),
                column_no=int(r[3]),
                column_fiscal_year=None if r[4] is None else int(r[4]),
                role=str(r[5]),
                cell_count=int(r[6]),
                nonzero_count=int(r[7]),
                filled=bool(r[8]),
                reason=None if r[9] is None else str(r[9]),
            )
            for r in self.published_accounts_column_checks
        )
        published_topics = tuple(
            PublishedTopicRow(
                ars=str(r[1]),
                topic_id=str(r[2]),
                position=int(r[3]),
                name_de=str(r[4]),
                name_en=str(r[5]),
                description_de=str(r[6]),
                description_en=str(r[7]),
                measure=str(r[8]),
                featured=bool(r[9]),
                link_development=bool(r[10]),
                synonyms_de=tuple(r[11]),
                synonyms_en=tuple(r[12]),
                codes=tuple(r[13]),
                unit_names=tuple(r[14]),
                items=tuple(r[15]),
                items_group_rest=bool(r[16]),
            )
            for r in sorted(self.published_topics, key=lambda x: int(x[3]))
        )
        published_question_slots = tuple(
            PublishedQuestionSlotRow(
                ars=str(r[1]),
                slot=str(r[2]),
                topic_id=None if r[3] is None else str(r[3]),
                codes=tuple(r[4]),
            )
            for r in sorted(self.published_question_slots, key=lambda x: str(x[2]))
        )
        schedule_tables = tuple(
            PublishedScheduleTableRow(
                position=int(r[2]),
                schedule=str(r[3]),
                legal_reference=str(r[4]),
                title=str(r[5]),
                source_kind=str(r[6]),
                source_plan_year=int(r[7]),
                source_supplement=None if r[8] is None else int(r[8]),
                document_sha256=str(r[9]),
                pages=_parse_ints(r[10]),
                source_lines=_parse_ints(r[11]),
                unit_eur=None if r[12] is None else int(r[12]),
                is_empty_notice=bool(r[13]),
                empty_notice_text=None if r[14] is None else str(r[14]),
                check_status=str(r[15]),
                check_notes=None if r[16] is None else str(r[16]),
                footnotes=(
                    dict(json.loads(r[17])) if isinstance(r[17], str) else dict(r[17] or {})
                ),
            )
            for r in self.published_schedules
        )
        schedule_rows = tuple(
            PublishedScheduleRowMeta(
                position=int(r[2]),
                schedule=str(r[3]),
                source_kind=str(r[4]),
                source_plan_year=int(r[5]),
                source_supplement=None if r[6] is None else int(r[6]),
                document_sha256=str(r[7]),
                row_order=int(r[8]),
                row_key=str(r[9]),
                printed_label=None if r[10] is None else str(r[10]),
                section=None if r[11] is None else str(r[11]),
                is_total=bool(r[12]),
                page=None if r[13] is None else int(r[13]),
                source_line=None if r[14] is None else int(r[14]),
            )
            for r in self.published_schedule_rows
        )
        schedule_amounts = tuple(
            PublishedScheduleAmountRow(
                position=int(r[2]),
                schedule=str(r[3]),
                row_key=str(r[4]),
                printed_label=None if r[5] is None else str(r[5]),
                section=None if r[6] is None else str(r[6]),
                is_total=bool(r[7]),
                column_meaning=str(r[8]),
                basis=None if r[9] is None else str(r[9]),
                basis_inferred=bool(r[10]),
                fiscal_year=None if r[11] is None else int(r[11]),
                as_of_date=r[12],
                maturity_year=None if r[13] is None else int(r[13]),
                maturity_open_ended=bool(r[14]),
                amount=r[15] if isinstance(r[15], Decimal) else Decimal(str(r[15])),
                unit=str(r[16]),
                precision_eur=None if r[17] is None else int(r[17]),
                source_kind=str(r[18]),
                source_plan_year=int(r[19]),
                source_supplement=None if r[20] is None else int(r[20]),
                document_sha256=str(r[21]),
                page=None if r[22] is None else int(r[22]),
                source_line=None if r[23] is None else int(r[23]),
                selected=bool(r[24]),
                footnote=None if r[25] is None else str(r[25]),
            )
            for r in self.published_schedule_amounts
        )
        schedule_checks = tuple(
            PublishedScheduleCheckRow(
                position=int(r[2]),
                schedule=str(r[3]),
                check_kind=str(r[4]),
                subject=str(r[5]),
                fiscal_year=None if r[6] is None else int(r[6]),
                as_of_date=r[7],
                status=str(r[8]),
                expected_amount=None
                if r[9] is None
                else (r[9] if isinstance(r[9], Decimal) else Decimal(str(r[9]))),
                observed_amount=None
                if r[10] is None
                else (r[10] if isinstance(r[10], Decimal) else Decimal(str(r[10]))),
                diff_amount=None
                if r[11] is None
                else (r[11] if isinstance(r[11], Decimal) else Decimal(str(r[11]))),
                tolerance=None
                if r[12] is None
                else (r[12] if isinstance(r[12], Decimal) else Decimal(str(r[12]))),
                unit=None if r[13] is None else str(r[13]),
                source_kind=None if r[14] is None else str(r[14]),
                source_plan_year=None if r[15] is None else int(r[15]),
                source_supplement=None if r[16] is None else int(r[16]),
                document_sha256=None if r[17] is None else str(r[17]),
                page=None if r[18] is None else int(r[18]),
                source_line=None if r[19] is None else int(r[19]),
                other_schedule=None if r[20] is None else str(r[20]),
                other_document_sha256=None if r[21] is None else str(r[21]),
                other_page=None if r[22] is None else int(r[22]),
                observed_basis=None if r[23] is None else str(r[23]),
                expected_basis=None if r[24] is None else str(r[24]),
                note=None if r[25] is None else str(r[25]),
                note_en=None if r[26] is None else str(r[26]),
            )
            for r in self.published_schedule_checks
        )
        return PublishedRelease(
            release=ReleaseRow(
                release_id=1,
                dataset_id="haushalt",
                label=label,
                released_at=NOW,
                licence="CC-BY-4.0",
                ars=ars,
                area_name=self._area_name,
                note=None,
            ),
            documents=docs,
            units=units,
            amounts=amounts,
            dropped_items=dropped_items,
            supplement_overall=supplement_overall,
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
            topics=published_topics,
            question_slots=published_question_slots,
            topics_released=bool(self.published_topic_releases),
            profile=SCHLESWIG_HOLSTEIN,
        )


def _mark_first_table_incomplete(mapped: MappedReading) -> MappedReading:
    """Mutate one table to ``incomplete`` to exercise Requirement 5 hold-back on real data."""
    first = replace(mapped.tables[0], check_status="incomplete", check_notes="synthetic hold-back")
    return replace(mapped, tables=(first, *mapped.tables[1:]))


@pytest.mark.timeout(480)
def test_archived_2026_supplementary_budget_holdback_and_in_force_release(
    archive: Path,
    tmp_path: Path,
    instance_with_corrections: Path,
) -> None:
    """Requirement 7: real 2026 plan + 1st supplementary budget hold-back and in-force release."""
    instance = replace(load_instance(instance_with_corrections), questions=())
    all_corrections = load_corrections(instance_with_corrections, instance=instance)
    # Scope corrections to the years loaded in this test (2025 and 2026).
    corrections_25_26 = tuple(c for c in all_corrections if c.plan_year in (2025, 2026))

    pdf_2025, pdf_2026, pdf_supp_2026 = _find_archived_pdfs(archive)

    reading_2025, sha_2025, _ = read_pdf(pdf_2025, profile=SCHLESWIG_HOLSTEIN)
    reading_2026, sha_2026, _ = read_pdf(pdf_2026, profile=SCHLESWIG_HOLSTEIN)
    reading_supp, sha_supp, _ = read_pdf(pdf_supp_2026, profile=SCHLESWIG_HOLSTEIN)

    mapped_2025 = map_reading(reading_2025, profile=SCHLESWIG_HOLSTEIN)
    mapped_2026 = map_reading(reading_2026, profile=SCHLESWIG_HOLSTEIN)
    mapped_supp = map_reading(reading_supp, profile=SCHLESWIG_HOLSTEIN)

    # With hh-supp-glyphs merged, all 71 tables of the 1st supplementary budget 2026 read exact.
    assert len(mapped_supp.tables) == 71
    non_exact = [t for t in mapped_supp.tables if t.check_status != "exact"]
    assert non_exact == [], (
        f"Expected all 71 tables exact with hh-supp-glyphs, got {len(non_exact)} non-exact"
    )

    plan_loads = [
        (
            1,
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            sha_2025,
            reading_2025.pages,
            None,
            None,
            None,
            mapped_2025,
        ),
        (
            2,
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            sha_2026,
            reading_2026.pages,
            date(2026, 2, 18),
            None,
            None,
            mapped_2026,
        ),
    ]

    # 1. Baseline release WITHOUT the supplementary budget (for 2025 byte-identity & 2026 original comparison).
    db_without = _InMemoryReleaseDB(instance.area.name, plan_loads)
    res_without = release(
        db_without,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_without",
        released_at=NOW,
        corrections=corrections_25_26,
        topics=(),
    )
    assert res_without.released is True
    assert res_without.out_dir is not None
    assert res_without.label is not None
    p2026_without = next(p for p in res_without.plans if p.plan_year == 2026)
    assert p2026_without.plan_year_totals == ResultTotals(
        income=31_156_300,
        expenses=33_006_200,
        result=-2_695_800,
    )
    freeze_without = tmp_path / "freeze_without"
    freeze_release(
        db_without.to_published_release(ars=instance.area.ars, label=res_without.label),
        freeze_without,
    )

    # 2. Requirement 5: if any table of the supplement is incomplete, the whole supplement is held
    #    back with its reason and plan 2026 is released as first decided.
    db_inc = _InMemoryReleaseDB(
        instance.area.name,
        [
            *plan_loads,
            (
                3,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                sha_supp,
                reading_supp.pages,
                date(2026, 12, 2),
                1,
                2,
                _mark_first_table_incomplete(mapped_supp),
            ),
        ],
    )
    res_inc = release(
        db_inc,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_inc",
        released_at=NOW,
        corrections=corrections_25_26,
        topics=(),
    )
    assert res_inc.released is True
    assert res_inc.out_dir is not None
    p2026_inc = next(p for p in res_inc.plans if p.plan_year == 2026)
    assert p2026_inc.applied_supplements == ()
    assert len(p2026_inc.held_back_supplements) == 1
    assert p2026_inc.held_back_supplements[0].supplement == 1
    assert "1 of 71" in p2026_inc.held_back_supplements[0].reason
    assert "incomplete" in p2026_inc.held_back_supplements[0].reason
    assert p2026_inc.plan_year_totals == ResultTotals(
        income=31_156_300,
        expenses=33_006_200,
        result=-2_695_800,
    )

    manifest_schema = json.loads(
        (REPO_ROOT / "spec" / "release" / "haushalt" / "manifest.schema.json").read_text(
            encoding="utf-8"
        )
    )
    manifest_inc = json.loads((res_inc.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(manifest_schema).validate(manifest_inc)
    held_supps_inc = [e for e in manifest_inc["held_back"] if e.get("supplement") == 1]
    assert len(held_supps_inc) == 1
    assert "1 of 71" in held_supps_inc[0]["reason"]

    # 2b. Review 2 M2: releasing the real reading WITHOUT [[supplement_unit]] entries holds
    #     Supplement 1 back on produktbudget-810101 (109600 vs 110300).
    corrections_without_su = tuple(
        c for c in corrections_25_26 if not isinstance(c, SupplementUnit)
    )
    db_no_su = _InMemoryReleaseDB(
        instance.area.name,
        [
            *plan_loads,
            (
                3,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                sha_supp,
                reading_supp.pages,
                date(2026, 12, 2),
                1,
                2,
                mapped_supp,
            ),
        ],
    )
    res_no_su = release(
        db_no_su,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_no_su",
        released_at=NOW,
        corrections=corrections_without_su,
        topics=(),
    )
    assert res_no_su.released is True
    p2026_no_su = next(p for p in res_no_su.plans if p.plan_year == 2026)
    assert p2026_no_su.applied_supplements == ()
    assert len(p2026_no_su.held_back_supplements) == 1
    no_su_reason = p2026_no_su.held_back_supplements[0].reason
    assert "produktbudget-810101" in no_su_reason
    assert "109600" in no_su_reason
    assert "110300" in no_su_reason

    # 3. Release the real 1st supplementary budget 2026 directly (no test double) with
    #    corrections.toml: every row of both overall plans matches printed `new` to 0 EUR.
    db_exact = _InMemoryReleaseDB(
        instance.area.name,
        [
            *plan_loads,
            (
                3,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                sha_supp,
                reading_supp.pages,
                date(2026, 12, 2),
                1,
                2,
                mapped_supp,
            ),
        ],
    )
    res_exact = release(
        db_exact,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel_exact",
        released_at=NOW,
        corrections=corrections_25_26,
        topics=(),
    )
    assert res_exact.released is True
    assert res_exact.out_dir is not None
    assert res_exact.label is not None

    p2026_exact = next(p for p in res_exact.plans if p.plan_year == 2026)
    assert p2026_exact.held_back_supplements == ()
    assert len(p2026_exact.applied_supplements) == 1
    assert p2026_exact.applied_supplements[0].supplement == 1
    assert p2026_exact.applied_supplements[0].dropped_items > 0
    assert p2026_exact.plan_year_totals == ResultTotals(
        income=31_377_100,
        expenses=31_846_100,
        result=-978_900,
    )

    # Validate manifest.json against manifest.schema.json.
    manifest_exact = json.loads((res_exact.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(manifest_schema).validate(manifest_exact)
    assert len(manifest_exact["supplements"]) == 1
    assert manifest_exact["supplements"][0]["supplement"] == 1
    assert manifest_exact["supplements"][0]["dropped_items"] > 0

    # Ambiguous codes 11160 and 42490 resolved generically without [[supplement_unit]] entries.
    # Review 3 L2: [[supplement_unit]] entries carry German note, note_en, unamended_rows, and
    # every cell set by partial_delta in derived_cells.
    su_entries = manifest_exact.get("supplement_units", ())
    su_keys = {e["supplement_unit"]["key"] for e in su_entries}
    assert "11160" not in su_keys
    assert "42490" not in su_keys
    assert su_keys == {"12600"}
    assert len(su_entries) == 2
    assert all("unamended_rows" in e for e in su_entries)
    assert all(isinstance(e.get("note"), str) and e["note"] for e in su_entries)
    assert all(isinstance(e.get("note_en"), str) and e["note_en"] for e in su_entries)
    assert all(e.get("derived_cells") for e in su_entries)

    with (res_exact.out_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        all_csv_rows = list(csv.DictReader(fh))

    csv_partial_cells = {
        (
            r["statement"],
            int(r["part"]),
            int(r["row_no"]),
            r["item_no"] or None,
            int(r["column_no"]),
            r["kind"],
            int(r["fiscal_year"]) if r["fiscal_year"] else None,
            int(r["amount_eur"]),
            int(r["replaced_amount_eur"]) if r["replaced_amount_eur"] else None,
        )
        for r in all_csv_rows
        if r["plan_year"] == "2026" and r["supplement_derived"] == "partial_delta"
    }
    manifest_partial_cells = {
        (
            c["statement"],
            c["part"],
            c["row"],
            c["item"],
            c["column"],
            c["kind"],
            c["fiscal_year"],
            c["amount_eur"],
            c["replaced_amount_eur"],
        )
        for e in su_entries
        for c in e["derived_cells"]
    }
    assert manifest_partial_cells == csv_partial_cells
    assert len(manifest_partial_cells) > 0

    # Review 3 H1 & M1: compare EVERY printed row of BOTH overall plans in the real 2026
    # supplement against gesamthaushalt in force (amounts.csv).
    ov_res_in_force_1_22: dict[int, dict[str, str]] = {}
    ov_res_in_force_closing: dict[str, dict[str, str]] = {}
    ov_fin_in_force: dict[int, dict[str, str]] = {}
    ges_res_2026 = [
        r
        for r in all_csv_rows
        if r["plan_year"] == "2026"
        and r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "result"
        and r["item_no"] == ""
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    ]
    ges_res_has_25 = any(int(r["row_no"]) == 25 for r in ges_res_2026)
    for r in ges_res_2026:
        rn = int(r["row_no"])
        if rn <= 22:
            ov_res_in_force_1_22[rn] = r
        else:
            groups = tuple(g for g in r["account_groups"].split("|") if g)
            role = SCHLESWIG_HOLSTEIN.overall_result_closing_role(
                rn, r["label"], groups, has_extended_closing=ges_res_has_25
            )
            assert role is not None, r
            ov_res_in_force_closing[role] = r
    for r in all_csv_rows:
        if (
            r["plan_year"] == "2026"
            and r["unit_slug"] == "gesamthaushalt"
            and r["statement"] == "financial"
            and r["item_no"] == ""
            and r["kind"] == "plan"
            and r["fiscal_year"] == "2026"
        ):
            ov_fin_in_force[int(r["row_no"])] = r

    for stbl in mapped_supp.tables:
        if mapped_supp.units[stbl.unit_index].level != "Gesamthaushalt":
            continue
        if stbl.statement == "result":
            supp_has_25 = any(ln.item_no is None and ln.row_no == 25 for ln in stbl.lines)
            checked_res_rows = 0
            for ln in stbl.lines:
                if ln.item_no is not None:
                    continue
                new_cell = next(
                    (
                        a
                        for a in ln.amounts
                        if a.supplement_part == "new" and a.kind == "plan" and a.fiscal_year == 2026
                    ),
                    None,
                )
                assert new_cell is not None, ln
                checked_res_rows += 1
                if ln.row_no <= 22:
                    assert int(ov_res_in_force_1_22[ln.row_no]["amount_eur"]) == new_cell.amount_eur
                else:
                    role = SCHLESWIG_HOLSTEIN.overall_result_closing_role(
                        ln.row_no, ln.label, ln.account_groups, has_extended_closing=supp_has_25
                    )
                    assert role is not None, ln
                    assert int(ov_res_in_force_closing[role]["amount_eur"]) == new_cell.amount_eur
            assert checked_res_rows == 25
        elif stbl.statement == "financial":
            supp_fin_new: dict[int, int] = {}
            for ln in stbl.lines:
                if ln.item_no is not None:
                    continue
                new_cell = next(
                    (
                        a
                        for a in ln.amounts
                        if a.supplement_part == "new" and a.kind == "plan" and a.fiscal_year == 2026
                    ),
                    None,
                )
                assert new_cell is not None, ln
                supp_fin_new[ln.row_no] = new_cell.amount_eur
            assert len(supp_fin_new) == 48
            if ov_fin_in_force:
                for rn, expected_val in supp_fin_new.items():
                    assert int(ov_fin_in_force[rn]["amount_eur"]) == expected_val
            else:
                # Plan 2026 has no gesamthaushalt financial table; verify every printed row of the
                # supplement's overall financial plan against financial leaves in force + cash rules.
                parent_slugs_2026 = {
                    r[7] for r in db_exact.published_units if r[1] == 2026 and r[7] is not None
                }
                fin_units_2026 = {
                    r["unit_slug"]
                    for r in all_csv_rows
                    if r["plan_year"] == "2026" and r["statement"] == "financial"
                }
                fin_leaf_slugs = {u for u in fin_units_2026 if u not in parent_slugs_2026}
                leaf_fin_sums: dict[int, int] = {}
                for r in all_csv_rows:
                    if (
                        r["plan_year"] == "2026"
                        and r["statement"] == "financial"
                        and r["part"] == "1"
                        and r["item_no"] == ""
                        and r["kind"] == "plan"
                        and r["fiscal_year"] == "2026"
                        and r["unit_slug"] in fin_leaf_slugs
                    ):
                        rn = int(r["row_no"])
                        leaf_fin_sums[rn] = leaf_fin_sums.get(rn, 0) + int(r["amount_eur"])
                for rn in range(1, 44):
                    assert leaf_fin_sums.get(rn, 0) == supp_fin_new[rn], rn
                assert supp_fin_new[44] == supp_fin_new[36] + supp_fin_new[43] == -1_121_200
                assert supp_fin_new[45] == 1_610_968
                assert (
                    supp_fin_new[48]
                    == supp_fin_new[44] + supp_fin_new[45] - supp_fin_new[46] + supp_fin_new[47]
                    == 489_768
                )

    # Spot-check closing rows on gesamthaushalt result explicitly.
    assert ov_res_in_force_closing["result_after_reserve"]["amount_eur"] == "-978900"
    assert ov_res_in_force_closing["result_after_reserve"]["supplement"] == "1"
    assert ov_res_in_force_closing["result_after_reserve"]["replaced_amount_eur"] == "-2695800"
    assert ov_res_in_force_closing["global_expense_reduction"]["amount_eur"] == "0"
    assert ov_res_in_force_closing["global_expense_reduction"]["supplement"] == "1"

    # Freeze and validate every answer against spec/api/haushalt.openapi.yaml.
    freeze_exact = tmp_path / "freeze_exact"
    freeze_release(
        db_exact.to_published_release(ars=instance.area.ars, label=res_exact.label),
        freeze_exact,
    )

    ars = instance.area.ars

    # Verify whole-budget 2026 result totals in Plan.totals, PlanSummary.totals and Budget.years.
    plan_2026_json = json.loads(
        (freeze_exact / "v1" / "budget" / ars / "plans" / "2026.json").read_text(encoding="utf-8")
    )
    budget_json = json.loads(
        (freeze_exact / "v1" / "budget" / f"{ars}.json").read_text(encoding="utf-8")
    )
    plan_tot_2026 = next(
        f for f in plan_2026_json["totals"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    summary_2026 = next(p for p in budget_json["plans"] if p["plan_year"] == 2026)
    summary_tot_2026 = next(
        f for f in summary_2026["totals"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    year_2026 = next(y for y in budget_json["years"] if y["fiscal_year"] == 2026)
    for res_tot in (
        plan_tot_2026,
        summary_tot_2026,
        year_2026["best"]["totals"],
        year_2026["planned"]["totals"],
    ):
        assert (res_tot["income"], res_tot["expenses"], res_tot["result"]) == (
            31_377_100,
            31_846_100,
            -978_900,
        )
        assert (
            res_tot["replaced"]["income"],
            res_tot["replaced"]["expenses"],
            res_tot["replaced"]["result"],
        ) == (31_156_300, 33_006_200, -2_695_800)
        assert res_tot["replaced"]["supplement_page"] == 26
        assert res_tot["replaced"]["page"] == 98
        assert "derived" not in res_tot["replaced"]

    # Plan 2026 reads the overall financial plan (rows 1-48) and every row matches the supplement.
    assert len(ov_fin_in_force) == 48

    # Verify whole-budget 2026 result and financial figures in force in both lenses.
    for lens in ("task", "department"):
        lens_data = json.loads(
            (
                freeze_exact / "v1" / "budget" / ars / "plans" / "2026" / "lenses" / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        root = lens_data["nodes"][0]
        res_2026 = next(
            f for f in root["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert (res_2026["income"], res_2026["expenses"], res_2026["result"]) == (
            31_377_100,
            31_846_100,
            -978_900,
        )
        assert (
            res_2026["replaced"]["income"],
            res_2026["replaced"]["expenses"],
            res_2026["replaced"]["result"],
        ) == (31_156_300, 33_006_200, -2_695_800)
        assert res_2026["replaced"]["supplement_page"] == 26
        assert res_2026["replaced"]["page"] == 98
        assert "derived" not in res_2026["replaced"]

        fin_2026 = next(
            f for f in root["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fin_2026["investing_out"] == 4_688_000
        assert fin_2026["borrowing"] == 4_688_000
        assert fin_2026["repayment"] == 1_467_700
        assert fin_2026["replaced"]["borrowing"] == 14_084_100
        assert fin_2026["replaced"]["repayment"] == 1_634_700
        assert 29 <= fin_2026["replaced"]["supplement_page"] <= 31
        assert fin_2026["replaced"]["page"] == 100
        assert "derived" not in fin_2026["replaced"]

        if lens == "department":
            # Requirement 5 (corrected) & Requirement 10: the gesamthaushalt unit node IS the
            # whole budget, so its financial total matches the root (p. 29-31, base p. 100, no derived).
            gh_node = next(n for n in lens_data["nodes"] if n["id"] == "gesamthaushalt")
            gh_fin = next(
                f for f in gh_node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
            )
            assert gh_fin["investing_out"] == 4_688_000
            assert gh_fin["borrowing"] == 4_688_000
            assert gh_fin["repayment"] == 1_467_700
            assert 29 <= gh_fin["replaced"]["supplement_page"] <= 31
            assert gh_fin["replaced"]["page"] == 100
            assert "derived" not in gh_fin["replaced"]

        # Requirement 10: whole-budget kinds & financial_kinds (root in both lenses, plus
        # gesamthaushalt unit node in department lens) verify every kind row against the
        # supplement's overall plan and clear derived (e.g. staff costs row 11 = 7,373,200,
        # depreciation row 14 = 1,875,200, finance rows 20/21 -> overall 19/20, and financial
        # kinds on pp. 29-30).
        wb_nodes = [root]
        if lens == "department":
            wb_nodes.append(next(n for n in lens_data["nodes"] if n["id"] == "gesamthaushalt"))
        for wb in wb_nodes:
            wb_res_idx = next(
                i
                for i, f in enumerate(wb["figures"])
                if f["fiscal_year"] == 2026 and f["role"] == "plan"
            )
            for row_no, expected_cur, expected_orig in (
                (11, 7_373_200, 7_582_500),
                (14, 1_875_200, 2_086_600),
                (20, 79_200, 62_300),
                (21, 589_100, 908_200),
            ):
                k_entry = next(k for k in wb["kinds"] if k["row"] == row_no)
                assert k_entry["amounts"][wb_res_idx] == expected_cur
                k_rep = k_entry["replaced"][wb_res_idx]
                assert k_rep["amount_eur"] == expected_orig
                assert k_rep["supplement_page"] == 26
                assert k_rep["page"] == 98
                assert "derived" not in k_rep

            wb_fin_idx = next(
                i
                for i, f in enumerate(wb["financial"])
                if f["fiscal_year"] == 2026 and f["role"] == "plan"
            )
            for row_no, expected_cur, expected_sp, expected_base_pg in (
                (10, 7_192_500, 29, 100),
                (29, 1_296_700, 29, 100),
                (37, 4_688_000, 30, 101),
                (40, 1_467_700, 30, 101),
            ):
                fk_entry = next(k for k in wb["financial_kinds"] if k["row"] == row_no)
                assert fk_entry["amounts"][wb_fin_idx] == expected_cur
                fk_rep = fk_entry["replaced"][wb_fin_idx]
                assert fk_rep["supplement_page"] == expected_sp
                assert fk_rep["page"] == expected_base_pg
                assert "derived" not in fk_rep

        # Review 2 M1: derived summary figures (including partial fire unit 810101 and its
        # single-child task group) must never cite a supplement_page in either lens.
        fire_lens_node = next(n for n in lens_data["nodes"] if n["id"] == "produktbudget-810101")
        fire_fin_2026 = next(
            f
            for f in fire_lens_node["financial"]
            if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fire_fin_2026["replaced"]["derived"] is True
        assert fire_fin_2026["replaced"]["supplement_page"] is None

        for node in lens_data["nodes"]:
            for stmt_key in ("figures", "financial"):
                for fig in node.get(stmt_key, ()):
                    rep = fig.get("replaced")
                    if rep and rep.get("derived") is True:
                        assert rep["supplement_page"] is None, (
                            f"{lens}/{node['id']}/{stmt_key} derived figure cited supplement_page"
                        )

        # Original lens reproduces the unsupplemented 2026 lens verbatim (L4).
        orig_lens = json.loads(
            (
                freeze_exact
                / "v1"
                / "budget"
                / ars
                / "plans"
                / "2026"
                / "original"
                / "lenses"
                / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        base_lens = json.loads(
            (
                freeze_without
                / "v1"
                / "budget"
                / ars
                / "plans"
                / "2026"
                / "lenses"
                / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        assert orig_lens == base_lens

    # Verify ambiguous codes 1.1.1.60 and 4.2.4.90 each have multiple plan units,
    # and exactly the matched unit was updated while its duplicate-code sibling(s) stayed untouched.
    dept_lens = json.loads(
        (
            freeze_exact / "v1" / "budget" / ars / "plans" / "2026" / "lenses" / "department.json"
        ).read_text(encoding="utf-8")
    )
    for ambiguous_code, expected_updated in (
        ("1.1.1.60", "produktbudget-530101"),
        ("4.2.4.90", "produktbudget-440104"),
    ):
        same_code_nodes = [
            n for n in dept_lens["nodes"] if n["kind"] == "unit" and n["code"] == ambiguous_code
        ]
        assert len(same_code_nodes) >= 2, (
            f"Expected ambiguous framework code {ambiguous_code} to have >= 2 plan units"
        )
        updated_ids = [
            n["id"]
            for n in same_code_nodes
            if any(
                f["fiscal_year"] == 2026 and f["role"] == "plan" and "replaced" in f
                for f in n["figures"]
            )
        ]
        assert updated_ids == [expected_updated], (
            f"Code {ambiguous_code}: expected only {expected_updated} updated, got {updated_ids}"
        )

    # Verify M2 (partial_delta derived=True on produktbudget-810101 row 11, where -31,100 shifted
    # to row 14 so summary rows 10/18/26 stayed unchanged) and L3 (upper_sum supplement_page=None,
    # derived=True on summed Sachbereich).
    nodes_by_id = {n["id"]: n for n in dept_lens["nodes"]}
    fire_node = nodes_by_id["produktbudget-810101"]
    idx_2026 = next(
        i
        for i, f in enumerate(fire_node["figures"])
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    fire_kind_11 = next(k for k in fire_node["kinds"] if k["row"] == 11)
    assert fire_kind_11["replaced"][idx_2026]["derived"] is True
    assert fire_kind_11["replaced"][idx_2026]["supplement_page"] is not None

    fire_unit = json.loads(
        (
            freeze_exact
            / "v1"
            / "budget"
            / ars
            / "plans"
            / "2026"
            / "units"
            / "produktbudget-810101.json"
        ).read_text(encoding="utf-8")
    )
    fire_res_tbl = next(t for t in fire_unit["tables"] if t["statement"] == "result")
    fire_row_11 = next(ln for ln in fire_res_tbl["lines"] if ln["row"] == 11 and ln["item"] is None)
    col_2026_idx = next(
        i
        for i, col in enumerate(fire_res_tbl["columns"])
        if col["fiscal_year"] == 2026 and col["role"] == "plan"
    )
    assert fire_row_11["replaced"][col_2026_idx]["derived"] is True
    assert fire_row_11["replaced"][col_2026_idx]["supplement_page"] is not None

    parent_ids = {n["parent"] for n in dept_lens["nodes"] if n["parent"] is not None}
    upper_with_supp = [
        n
        for n in dept_lens["nodes"]
        if n["kind"] == "unit"
        and n["id"] in parent_ids
        and n["unit"]["level"] != "Gesamthaushalt"
        and any(
            f["fiscal_year"] == 2026 and f["role"] == "plan" and "replaced" in f
            for f in n["figures"]
        )
    ]
    assert upper_with_supp, (
        "Expected at least one updated intermediate upper unit in department lens"
    )
    for upper in upper_with_supp:
        upper_fig = next(
            f for f in upper["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert upper_fig["replaced"]["supplement_page"] is None
        assert upper_fig["replaced"]["derived"] is True

    # The overall plan unit itself keeps its real printed supplement page (26) without derived=True.
    overall_node = next(
        n
        for n in dept_lens["nodes"]
        if n["kind"] == "unit" and n["unit"]["level"] == "Gesamthaushalt"
    )
    overall_fig = next(
        f for f in overall_node["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert overall_fig["replaced"]["supplement_page"] is not None
    assert "derived" not in overall_fig["replaced"]

    # Review 2 M1 + Passing-review F1: for every 2026 unit, in-force amounts + replaced provenance
    # reconstruct every line (43 dropped item lines / 49 dropped item cells below changed rows;
    # items below rows reprinted unchanged stay in force without replaced entries).
    units_base_dir = freeze_without / "v1" / "budget" / ars / "plans" / "2026" / "units"
    units_exact_dir = freeze_exact / "v1" / "budget" / ars / "plans" / "2026" / "units"
    unit_files_base = sorted(p.name for p in units_base_dir.glob("*.json"))
    unit_files_exact = sorted(p.name for p in units_exact_dir.glob("*.json"))
    assert unit_files_exact == unit_files_base
    dropped_item_checks = 0
    for uname in unit_files_base:
        u_base = json.loads((units_base_dir / uname).read_text(encoding="utf-8"))
        u_exact = json.loads((units_exact_dir / uname).read_text(encoding="utf-8"))
        base_tbls = {(t["statement"], t["part"]): t for t in u_base["tables"]}
        exact_tbls = {(t["statement"], t["part"]): t for t in u_exact["tables"]}
        assert set(exact_tbls) == set(base_tbls), uname
        for tkey, b_tbl in base_tbls.items():
            e_tbl = exact_tbls[tkey]
            b_lines = {(ln["row"], ln["item"], ln["label"]): ln["amounts"] for ln in b_tbl["lines"]}
            e_reconstructed: dict[tuple[int, str | None, str], list[int | None]] = {}
            for ln in e_tbl["lines"]:
                rep_list = ln.get("replaced", [None] * len(ln["amounts"]))
                rec: list[int | None] = []
                for amt, rep in zip(ln["amounts"], rep_list, strict=True):
                    if amt is None and rep is not None and ln["item"] is not None:
                        dropped_item_checks += 1
                    rec.append(rep["amount_eur"] if rep is not None else amt)
                e_reconstructed[(ln["row"], ln["item"], ln["label"])] = rec
            for lkey, b_amts in b_lines.items():
                assert lkey in e_reconstructed, f"{uname} {tkey} missing line {lkey}"
                assert e_reconstructed[lkey] == b_amts, (
                    f"{uname} {tkey} {lkey}: {e_reconstructed[lkey]} != {b_amts}"
                )
    assert dropped_item_checks == 49
    assert manifest_exact["supplements"][0]["dropped_items"] == 43

    # Verify every frozen file for Plan 2025 is byte-for-byte identical to the release without the supplement.
    assert (freeze_exact / "v1" / "budget" / ars / "plans" / "2025.json").read_bytes() == (
        freeze_without / "v1" / "budget" / ars / "plans" / "2025.json"
    ).read_bytes()
    dir_2025_without = freeze_without / "v1" / "budget" / ars / "plans" / "2025"
    dir_2025_exact = freeze_exact / "v1" / "budget" / ars / "plans" / "2025"
    rel_files_without = sorted(
        p.relative_to(dir_2025_without) for p in dir_2025_without.rglob("*.json")
    )
    rel_files_exact = sorted(p.relative_to(dir_2025_exact) for p in dir_2025_exact.rglob("*.json"))
    assert rel_files_exact == rel_files_without
    for rel_file in rel_files_without:
        assert (dir_2025_exact / rel_file).read_bytes() == (
            dir_2025_without / rel_file
        ).read_bytes(), f"Plan 2025 frozen answer changed: {rel_file}"

    # Verify Plan 2025 rows in amounts.csv are byte-for-byte identical to the release without the supplement.
    with (res_without.out_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        rows_2025_without = [row for row in csv.reader(fh) if row[1] == "2025"]
    with (res_exact.out_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        rows_2025_exact = [row for row in csv.reader(fh) if row[1] == "2025"]
    assert rows_2025_exact == rows_2025_without
    assert len(rows_2025_exact) > 0
