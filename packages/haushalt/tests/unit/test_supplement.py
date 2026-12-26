"""Fixture unit tests for supplementary budget matching, figures in force, and hold-back checks.

Covers Requirements 3, 4 and 5 of hh-supp-load without a PostgreSQL server,
exercising ``haushalt.release.release`` end-to-end against an in-memory cursor.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from haushalt.instance import (
    AreaConfig,
    Assign,
    Correction,
    FrameworkConfig,
    InstanceConfig,
    SupplementUnit,
)
from haushalt.load import MappedReading, map_reading
from haushalt.release import format_release_summary, release
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import OVERALL_FINANCIAL, OVERALL_RESULT_BASE, PARTIAL_RESULT_27, RULES
from malenter.reading import Column, Item, Reading, Row, Table, Unit

pytestmark = pytest.mark.unit

ARS = "999990000000"
REPO_ROOT = Path(__file__).resolve().parents[4]
PLAN_SHA = "1" * 64
SUPP1_SHA = "2" * 64
SUPP2_SHA = "3" * 64
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _plan_cols(statement: str, year: int = 2026) -> list[Column]:
    if statement == "result":
        return [
            Column(5, "plan", year - 1, 250.0),
            Column(6, "plan", year, 320.0),
            Column(7, "plan", year + 1, 390.0),
        ]
    return [
        Column(5, "plan", year - 1, 220.0),
        Column(6, "plan", year, 290.0),
        Column(7, "commitment", None, 360.0),
        Column(8, "plan", year + 1, 430.0),
    ]


def _supp_result_cols(year: int = 2026) -> list[Column]:
    return [
        Column(4, "plan", year, 200.0, part="previous"),
        Column(5, "plan", year, 260.0, part="more"),
        Column(6, "plan", year, 320.0, part="less"),
        Column(7, "plan", year, 380.0, part="new"),
    ]


def _supp_fin_cols(year: int = 2026) -> list[Column]:
    return [
        Column(4, "plan", year, 200.0, part="previous"),
        Column(5, "plan", year, 240.0, part="change"),
        Column(6, "plan", year, 280.0, part="new"),
        Column(7, "commitment", year, 320.0, part="previous"),
        Column(8, "commitment", year, 360.0, part="change"),
        Column(9, "commitment", year, 400.0, part="new"),
    ]


def _build_plan_rows(
    statement: str,
    cols: Sequence[Column],
    overrides: dict[int, dict[int, int]],
    *,
    overall: bool = False,
    page: int = 10,
    include_financing: bool = False,
) -> dict[int, Row]:
    if overall and statement == "result":
        active_rules = OVERALL_RESULT_BASE
        last = 22
    elif overall and statement == "financial":
        active_rules = tuple(r for r in OVERALL_FINANCIAL if r.total <= 43)
        last = 43
    elif statement == "financial" and include_financing:
        active_rules = RULES["financial"]
        last = 43
    else:
        active_rules = tuple(r for r in RULES[statement] if not r.optional)
        last = max(r.total for r in active_rules)
    total_nos = {r.total for r in active_rules}

    rows: dict[int, Row] = {}
    for rn in range(1, last + 1):
        if rn not in total_nos:
            row_vals = {c.number: overrides.get(rn, {}).get(c.number, 0) for c in cols}
            rows[rn] = Row(number=rn, page=page, groups=[], words=[f"Zeile {rn}"], amounts=row_vals)
    for rule in active_rules:
        row_vals = {
            c.number: sum(rows[n].amounts[c.number] for n in rule.plus)
            - sum(rows[n].amounts[c.number] for n in rule.minus)
            for c in cols
        }
        rows[rule.total] = Row(
            number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=row_vals
        )
    return dict(sorted(rows.items()))


def _build_supp_result_rows(
    prev_overrides: dict[int, int],
    new_overrides: dict[int, int],
    *,
    overall: bool = False,
    use_27: bool = False,
    page: int = 20,
) -> dict[int, Row]:
    if overall:
        active_rules = OVERALL_RESULT_BASE
        last = 22
    elif use_27:
        active_rules = PARTIAL_RESULT_27
        last = 27
    else:
        active_rules = tuple(r for r in RULES["result"] if not r.optional)
        last = 26
    total_nos = {r.total for r in active_rules}

    rows: dict[int, Row] = {}
    for rn in range(1, last + 1):
        if rn not in total_nos:
            p = prev_overrides.get(rn, 0)
            n = new_overrides.get(rn, 0)
            amts: dict[int, int] = {4: p, 7: n}
            if n > p:
                amts[5] = n - p
            elif n < p:
                amts[6] = p - n
            rows[rn] = Row(number=rn, page=page, groups=[], words=[f"Zeile {rn}"], amounts=amts)
    for rule in active_rules:
        p = sum(rows[k].amounts[4] for k in rule.plus) - sum(rows[k].amounts[4] for k in rule.minus)
        n = sum(rows[k].amounts[7] for k in rule.plus) - sum(rows[k].amounts[7] for k in rule.minus)
        amts = {4: p, 7: n}
        if n > p:
            amts[5] = n - p
        elif n < p:
            amts[6] = p - n
        rows[rule.total] = Row(
            number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=amts
        )
    return dict(sorted(rows.items()))


def _build_supp_fin_rows(
    prev_plan: dict[int, int],
    new_plan: dict[int, int],
    *,
    prev_commit: dict[int, int] | None = None,
    new_commit: dict[int, int] | None = None,
    overall: bool = False,
    include_financing: bool = False,
    page: int = 30,
) -> dict[int, Row]:
    pc = prev_commit or {}
    nc = new_commit or {}
    if overall:
        active_rules = tuple(r for r in OVERALL_FINANCIAL if r.total <= 43)
        last = 43
    elif include_financing:
        active_rules = RULES["financial"]
        last = 43
    else:
        active_rules = tuple(r for r in RULES["financial"] if not r.optional)
        last = 36
    total_nos = {r.total for r in active_rules}

    rows: dict[int, Row] = {}
    for rn in range(1, last + 1):
        if rn not in total_nos:
            p = prev_plan.get(rn, 0)
            n = new_plan.get(rn, 0)
            if overall:
                amts: dict[int, int] = {4: p, 7: n}
                if n > p:
                    amts[5] = n - p
                elif n < p:
                    amts[6] = p - n
            else:
                cp = pc.get(rn, 0)
                cn = nc.get(rn, 0)
                amts = {4: p, 5: n - p, 6: n, 7: cp, 8: cn - cp, 9: cn}
            rows[rn] = Row(number=rn, page=page, groups=[], words=[f"Zeile {rn}"], amounts=amts)
    for rule in active_rules:
        if overall:
            p = sum(rows[k].amounts[4] for k in rule.plus) - sum(
                rows[k].amounts[4] for k in rule.minus
            )
            n = sum(rows[k].amounts[7] for k in rule.plus) - sum(
                rows[k].amounts[7] for k in rule.minus
            )
            amts = {4: p, 7: n}
            if n > p:
                amts[5] = n - p
            elif n < p:
                amts[6] = p - n
        else:
            p = sum(rows[k].amounts[4] for k in rule.plus) - sum(
                rows[k].amounts[4] for k in rule.minus
            )
            n = sum(rows[k].amounts[6] for k in rule.plus) - sum(
                rows[k].amounts[6] for k in rule.minus
            )
            cp = sum(rows[k].amounts[7] for k in rule.plus) - sum(
                rows[k].amounts[7] for k in rule.minus
            )
            cn = sum(rows[k].amounts[9] for k in rule.plus) - sum(
                rows[k].amounts[9] for k in rule.minus
            )
            amts = {4: p, 5: n - p, 6: n, 7: cp, 8: cn - cp, 9: cn}
        rows[rule.total] = Row(
            number=rule.total, page=page, groups=[], words=[f"Summe {rule.total}"], amounts=amts
        )
    return dict(sorted(rows.items()))


class _FakeReleaseDB:
    """In-memory PostgreSQL double supporting ``haushalt.release.release`` with supplements."""

    def __init__(
        self,
        loads: Sequence[
            tuple[int, int, str, str, str, int, date | None, int | None, int | None, MappedReading]
        ],
    ) -> None:
        self._load_meta: list[tuple[Any, ...]] = []
        self._units: dict[int, list[tuple[Any, ...]]] = {}
        self._tables: dict[int, list[tuple[Any, ...]]] = {}
        self._lines: dict[int, list[tuple[Any, ...]]] = {}
        self._figures: dict[int, list[tuple[Any, ...]]] = {}
        self._docs_by_id: dict[int, tuple[Any, ...]] = {}
        self._published_documents: list[tuple[Any, ...]] = []
        self._published_units: list[tuple[Any, ...]] = []
        self._published_amounts: list[tuple[Any, ...]] = []
        self._published_held_back: list[tuple[Any, ...]] = []
        self._published_corrections: list[tuple[Any, ...]] = []
        self._published_dropped_items: list[tuple[Any, ...]] = []
        self._published_supplement_overall: list[tuple[Any, ...]] = []
        self._next_release_id = 1
        self._rows: list[tuple[Any, ...]] = []

        next_unit_id = 1
        next_table_id = 1
        next_line_id = 1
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
            self._docs_by_id[doc_id] = (doc_id, kind, title, url, sha256, pages, NOW, source_date)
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
                            )
                        )
                        if ln.item_no is None and ln.row_no in (10, 17, 18, 22, 26):
                            fig_rows.append((tid, ln.row_no, a.kind, a.fiscal_year, a.amount_eur))
                self._lines[tid] = join_rows
                self._figures[tid] = fig_rows
            table_rows.sort(key=lambda r: (r[1], r[2], r[3], r[0]))
            self._tables[load_id] = table_rows

    # psycopg-like connection/cursor facade
    @property
    def info(self) -> Any:
        class _Info:
            transaction_status = 0  # IDLE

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
                    db._rows = [("Musterstadt",)]
                elif "FROM haushalt.current_load" in sql and "cl.supplement IS NOT NULL" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is not None]
                elif "FROM haushalt.current_load" in sql:
                    db._rows = [m for m in db._load_meta if m[11] is None]
                elif "FROM haushalt.unit" in sql:
                    db._rows = list(db._units[int(params[0])])
                elif "FROM haushalt.plan_table" in sql and "JOIN haushalt.line" not in sql:
                    db._rows = list(db._tables[int(params[0])])
                elif "a.amount_cents IS NOT NULL" in sql:
                    db._rows = []
                elif "LEFT JOIN haushalt.amount" in sql:
                    tids = [int(tid) for tid in params[0]]
                    has_supp_part = "a.supplement_part" in sql
                    out: list[tuple[Any, ...]] = []
                    for tid in tids:
                        for row in db._lines.get(tid, ()):
                            out.append(row if has_supp_part else row[:14])
                    db._rows = out
                elif "l.row_no = ANY(%s)" in sql:
                    tids = [int(tid) for tid in params[0]]
                    row_nos = {int(r) for r in params[1]}
                    out = []
                    for tid in tids:
                        out.extend(row for row in db._figures.get(tid, ()) if row[1] in row_nos)
                    db._rows = out
                elif (
                    "FROM haushalt.tax_overview" in sql
                    or "FROM published.haushalt_tax_overview" in sql
                    or ("FROM core.release" in sql and "SELECT label" in sql)
                ):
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
                    db._published_documents.append(tuple(params))
                elif "INSERT INTO published.haushalt_amount" in sql and "SELECT" in sql:
                    # Plain table copy from haushalt.*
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
                            ik, acct, prod = (
                                SCHLESWIG_HOLSTEIN.classify_item_no(str(r[4]))
                                if r[4] is not None
                                else (None, None, None)
                            )
                            db._published_amounts.append(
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
                                    ik,
                                    acct,
                                    prod,
                                    None,
                                    None,
                                )
                            )
                elif "FROM published.haushalt_amount" in sql:
                    # Return without release_id, sorted by PK
                    cols = len(db._published_amounts[0]) if db._published_amounts else 0
                    want_supp = "supplement" in sql
                    rows = sorted(
                        db._published_amounts,
                        key=lambda r: (r[2], r[3], r[4], r[5], r[6], r[13]),
                    )
                    if want_supp:
                        db._rows = [r[1:] for r in rows]
                    else:
                        db._rows = [r[1:20] for r in rows] if cols >= 20 else [r[1:] for r in rows]
                elif "FROM published.haushalt_unit" in sql:
                    db._rows = sorted(
                        [r[1:] for r in db._published_units],
                        key=lambda r: (r[0], r[1]),
                    )
                elif "FROM published.haushalt_document" in sql:
                    want_supp = "supplement" in sql
                    rows = sorted(db._published_documents, key=lambda r: (r[1], r[5]))
                    if want_supp:
                        db._rows = [r[1:] for r in rows]
                    else:
                        db._rows = [r[1:10] for r in rows]
                return self

            def executemany(self, query: str, params_seq: Sequence[Sequence[Any]]) -> None:
                sql = " ".join(query.split())
                if "INSERT INTO published.haushalt_unit" in sql:
                    db._published_units.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_amount" in sql:
                    db._published_amounts.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_held_back" in sql:
                    db._published_held_back.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_correction" in sql:
                    db._published_corrections.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_dropped_item" in sql:
                    db._published_dropped_items.extend(tuple(p) for p in params_seq)
                elif "INSERT INTO published.haushalt_supplement_overall" in sql:
                    db._published_supplement_overall.extend(tuple(p) for p in params_seq)

            def fetchall(self) -> list[tuple[Any, ...]]:
                return list(db._rows)

            def fetchone(self) -> tuple[Any, ...] | None:
                return db._rows[0] if db._rows else None

        return _Cur()


def _make_instance(tmp_path: Path) -> InstanceConfig:
    return InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars=ARS, name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(key_levels=("Produktgruppe", "Produkt")),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )


def _base_plan_reading(
    *,
    it_old_val: int = 0,
    it_new_val: int = 500,
    fire_val: int = 900,
    with_detailed_items: bool = False,
    with_extra_financing: bool = False,
) -> MappedReading:
    """Build a 2026 plan with overall result plan, one Sachbereich, two 1.1.1.60 units, and one codeless fire unit."""
    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)

    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u_it_old = Unit("Produktbudget", "120103", "1.1.1.60", "IT alt")
    u_it_new = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    u_fire = Unit("Produktbudget", "810101", None, "Brandschutz")

    # Unit row overrides (row 1 = income, row 11 = expenses)
    it_old_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 0, 6: it_old_val, 7: 0}, 11: {5: 0, 6: it_old_val, 7: 0}},
        page=11,
    )
    it_new_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 100, 6: 200, 7: 200}, 11: {5: 400, 6: it_new_val, 7: 500}},
        page=12,
    )
    fire_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 50, 6: 100, 7: 100}, 11: {5: 800, 6: fire_val, 7: 900}},
        page=13,
    )

    tot_inc = {
        c.number: it_old_res[1].amounts[c.number]
        + it_new_res[1].amounts[c.number]
        + fire_res[1].amounts[c.number]
        for c in res_cols
    }
    tot_exp = {
        c.number: it_old_res[11].amounts[c.number]
        + it_new_res[11].amounts[c.number]
        + fire_res[11].amounts[c.number]
        for c in res_cols
    }
    sb1_res = _build_plan_rows("result", res_cols, {1: tot_inc, 11: tot_exp}, page=10)
    ov_res = _build_plan_rows("result", res_cols, {1: tot_inc, 11: tot_exp}, overall=True, page=5)

    it_old_fin = _build_plan_rows(
        "financial",
        fin_cols,
        {1: {5: 0, 6: it_old_val, 8: 0}, 10: {5: 0, 6: it_old_val, 8: 0}},
        page=21,
    )
    it_new_fin = _build_plan_rows(
        "financial",
        fin_cols,
        {
            1: {5: 100, 6: 200, 8: 200},
            10: {5: 400, 6: it_new_val, 8: 500},
            29: {5: 0, 6: 1000, 7: 300, 8: 0},
        },
        page=22,
    )
    fire_fin = _build_plan_rows(
        "financial",
        fin_cols,
        {1: {5: 50, 6: 100, 8: 100}, 10: {5: 800, 6: fire_val, 8: 900}},
        page=23,
    )

    tables: list[Table] = [
        Table(
            "result", 2026, Unit("", None, None, ""), [], res_cols, ov_res, pages=[5], overall=True
        ),
        Table("result", 2026, sb1, [], res_cols, sb1_res, pages=[10]),
        Table("result", 2026, u_it_old, [sb1], res_cols, it_old_res, pages=[11]),
        Table("result", 2026, u_it_new, [sb1], res_cols, it_new_res, pages=[12]),
        Table("result", 2026, u_fire, [sb1], res_cols, fire_res, pages=[13]),
        Table("financial", 2026, u_it_old, [sb1], fin_cols, it_old_fin, pages=[21]),
        Table("financial", 2026, u_it_new, [sb1], fin_cols, it_new_fin, pages=[22]),
        Table("financial", 2026, u_fire, [sb1], fin_cols, fire_fin, pages=[23]),
    ]

    if with_detailed_items:
        det_res = _build_plan_rows(
            "result",
            res_cols,
            {1: {5: 100, 6: 200, 7: 200}, 11: {5: 400, 6: it_new_val, 7: 500}},
            page=14,
        )
        det_res[1].items = [
            Item("4012000", 1, 14, ["40"], ["Ertrag A"], {5: 40, 6: 80, 7: 80}),
            Item("4013000", 1, 14, ["40"], ["Ertrag B"], {5: 60, 6: 120, 7: 120}),
        ]
        tables.append(Table("result", 2026, u_it_new, [sb1], res_cols, det_res, pages=[14]))

    if with_extra_financing:
        det_fin = _build_plan_rows(
            "financial",
            fin_cols,
            {1: {5: 50, 6: 100, 8: 100}, 10: {5: 800, 6: fire_val, 8: 900}},
            page=24,
        )
        extra = [
            Item("6927000", 36, 24, ["692"], ["Kreditaufnahme"], {5: 1000, 6: 5000, 7: 0, 8: 2000}),
            Item("7927000", 36, 24, ["792"], ["Tilgung"], {5: 200, 6: 400, 7: 0, 8: 300}),
        ]
        tables.append(
            Table(
                "financial",
                2026,
                u_fire,
                [sb1],
                fin_cols,
                det_fin,
                pages=[24],
                extra=extra,
            )
        )

    return map_reading(Reading(tables=tables, pages=30), profile=SCHLESWIG_HOLSTEIN)


def _read_csv_dicts(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_req3_matches_by_framework_code_assign_and_disambiguates_ambiguous_codes(
    tmp_path: Path,
) -> None:
    """Req 3: matches by key digits + [[assign]] and disambiguates duplicate codes via previous."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Supplement 1 changes IT (11160 -> produktbudget-530101): expenses 500 -> 650, investing 1000 -> 400
    # and Fire (12600 -> produktbudget-810101 via [[assign]]): income 100 -> 180.
    supp_tables = [
        Table(
            "result",
            2026,
            Unit("", None, None, ""),
            [],
            res_cols,
            _build_supp_result_rows({1: 300, 11: 1400}, {1: 380, 11: 1550}, overall=True, page=2),
            pages=[2],
            supplement=1,
            overall=True,
        ),
        Table(
            "financial",
            2026,
            Unit("", None, None, ""),
            [],
            res_cols,
            _build_supp_fin_rows(
                {1: 300, 10: 1400, 29: 1000},
                {1: 380, 10: 1550, 29: 400},
                overall=True,
                page=3,
            ),
            pages=[3],
            supplement=1,
            overall=True,
        ),
        Table(
            "result",
            2026,
            Unit("Produkt", "11160", None, "Informationstechnik"),
            [],
            res_cols,
            _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, use_27=True, page=4),
            pages=[4],
            supplement=1,
        ),
        Table(
            "financial",
            2026,
            Unit("Produkt", "11160", None, "Informationstechnik"),
            [],
            fin_cols,
            _build_supp_fin_rows(
                {1: 200, 10: 500, 29: 1000},
                {1: 200, 10: 650, 29: 400},
                prev_commit={29: 300},
                new_commit={29: 450},
                page=5,
            ),
            pages=[5],
            supplement=1,
        ),
        Table(
            "result",
            2026,
            Unit("Produkt", "12600", None, "Brandschutz"),
            [],
            res_cols,
            _build_supp_result_rows({1: 100, 11: 900}, {1: 180, 11: 900}, use_27=True, page=6),
            pages=[6],
            supplement=1,
        ),
        Table(
            "financial",
            2026,
            Unit("Produkt", "12600", None, "Brandschutz"),
            [],
            fin_cols,
            _build_supp_fin_rows({1: 100, 10: 900}, {1: 180, 10: 900}, page=7),
            pages=[7],
            supplement=1,
        ),
    ]
    supp = map_reading(Reading(tables=supp_tables, pages=10), profile=SCHLESWIG_HOLSTEIN)

    fake_db = _FakeReleaseDB(
        [
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                date(2026, 2, 18),
                None,
                None,
                plan,
            ),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                SUPP1_SHA,
                10,
                date(2026, 12, 2),
                1,
                1,
                supp,
            ),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire brigade"),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    assert res.out_dir is not None

    plan_summary = res.plans[0]
    assert plan_summary.plan_year_totals is not None
    assert (
        plan_summary.plan_year_totals.income,
        plan_summary.plan_year_totals.expenses,
        plan_summary.plan_year_totals.result,
    ) == (380, 1550, -1170)

    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    by_key = {
        (
            r["unit_slug"],
            r["statement"],
            int(r["part"]),
            int(r["row_no"]),
            r["item_no"],
            r["kind"],
            r["fiscal_year"],
        ): r
        for r in amounts
    }
    # produktbudget-530101 (not 120103) received the supplement change.
    it_row11 = by_key[("produktbudget-530101", "result", 1, 11, "", "plan", "2026")]
    assert it_row11["amount_eur"] == "650"
    assert it_row11["supplement"] == "1"
    assert it_row11["replaced_amount_eur"] == "500"
    assert it_row11["document_sha256"] == SUPP1_SHA
    assert it_row11["replaced_document_sha256"] == PLAN_SHA

    old_it_row11 = by_key[("produktbudget-120103", "result", 1, 11, "", "plan", "2026")]
    assert old_it_row11["amount_eur"] == "0"
    assert old_it_row11["supplement"] == ""

    # Upper units (Sachbereich, Gesamthaushalt) are sums of units in force.
    sb_row18 = by_key[("sachbereich-1", "result", 1, 18, "", "plan", "2026")]
    assert sb_row18["amount_eur"] == "1550"
    assert sb_row18["replaced_amount_eur"] == "1400"

    ov_row17 = by_key[("gesamthaushalt", "result", 1, 17, "", "plan", "2026")]
    assert ov_row17["amount_eur"] == "1550"
    assert ov_row17["replaced_amount_eur"] == "1400"


def test_req3_ambiguous_code_holds_back_unless_supplement_unit_pairs_and_partial_mode(
    tmp_path: Path,
) -> None:
    """Req 3: identical duplicate candidates hold back supplement; [[supplement_unit]] resolves it."""
    # Give both 1.1.1.60 units identical amounts (200 income, 500 expenses).
    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u_a = Unit("Produktbudget", "120103", "1.1.1.60", "IT A")
    u_b = Unit("Produktbudget", "530101", "1.1.1.60", "IT B")
    r_u = _build_plan_rows(
        "result", res_cols, {1: {5: 100, 6: 200, 7: 200}, 11: {5: 400, 6: 500, 7: 500}}, page=11
    )
    r_tot = _build_plan_rows(
        "result", res_cols, {1: {5: 200, 6: 400, 7: 400}, 11: {5: 800, 6: 1000, 7: 1000}}, page=10
    )
    r_ov = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 200, 6: 400, 7: 400}, 11: {5: 800, 6: 1000, 7: 1000}},
        overall=True,
        page=5,
    )
    f_u = _build_plan_rows(
        "financial", fin_cols, {1: {5: 100, 6: 200, 8: 200}, 10: {5: 400, 6: 500, 8: 500}}, page=21
    )
    plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    r_ov,
                    pages=[5],
                    overall=True,
                ),
                Table("result", 2026, sb1, [], res_cols, r_tot, pages=[10]),
                Table("result", 2026, u_a, [sb1], res_cols, r_u, pages=[11]),
                Table("result", 2026, u_b, [sb1], res_cols, r_u, pages=[12]),
                Table("financial", 2026, u_a, [sb1], fin_cols, f_u, pages=[21]),
                Table("financial", 2026, u_b, [sb1], fin_cols, f_u, pages=[22]),
            ],
            pages=30,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    s_res_cols = _supp_result_cols(2026)
    s_fin_cols = _supp_fin_cols(2026)
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 400, 11: 1000}, {1: 400, 11: 1100}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_fin_rows(
                        {1: 400, 10: 1000}, {1: 400, 10: 1100}, overall=True, page=3
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "IT"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 600}, page=4),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "IT"),
                    [],
                    s_fin_cols,
                    _build_supp_fin_rows({1: 200, 10: 500}, {1: 200, 10: 600}, page=5),
                    pages=[5],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Without [[supplement_unit]]: ambiguous -> held back!
    db_ambig = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res_held = release(
        db_ambig,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out_held",
        released_at=NOW,
        corrections=(),
    )
    assert res_held.released is True
    assert res_held.out_dir is not None
    # Plan released as first decided (expenses = 1000, not 1100).
    assert res_held.plans[0].plan_year_totals is not None
    assert res_held.plans[0].plan_year_totals.expenses == 1000
    manifest_held = json.loads((res_held.out_dir / "manifest.json").read_text(encoding="utf-8"))
    supp_hb = [e for e in manifest_held["held_back"] if e.get("supplement") == 1]
    assert len(supp_hb) == 1
    assert "11160" in supp_hb[0]["reason"]

    # With [[supplement_unit]] pairing 11160 -> produktbudget-530101: applies cleanly!
    db_paired = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    pair = SupplementUnit(
        plan_year=2026,
        supplement=1,
        supplement_key="11160",
        plan_slug="produktbudget-530101",
        reason="IT moved to 530101",
    )
    res_ok = release(
        db_paired,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out_ok",
        released_at=NOW,
        corrections=(pair,),
    )
    assert res_ok.released is True
    assert res_ok.plans[0].plan_year_totals is not None
    assert res_ok.plans[0].plan_year_totals.expenses == 1100


def test_req4_drops_stale_items_counts_them_and_applies_later_supplements_in_order(
    tmp_path: Path,
) -> None:
    """Req 4: items below reprinted rows are dropped & counted; supplement 2 builds on supplement 1."""
    plan = _base_plan_reading(with_detailed_items=True, with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Supplement 1: changes IT row 1 (200 -> 260, dropping 4012000 & 4013000 in 2026)
    # and Fire financing rows 37 (5000 -> 3000) & 40 (400 -> 350), dropping extra items in 2026.
    supp1 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 360, 11: 1400}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 360, 10: 1400, 29: 1000, 37: 3000, 40: 350},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 260, 11: 500}, page=4),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 260, 10: 500, 29: 1000},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 100, 10: 900, 37: 5000, 40: 400},
                        {1: 100, 10: 900, 37: 3000, 40: 350},
                        include_financing=True,
                        page=6,
                    ),
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Supplement 2: changes IT row 1 further (260 -> 310).
    supp2 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 360, 11: 1400}, {1: 410, 11: 1400}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=2,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 360, 10: 1400, 29: 1000, 37: 3000, 40: 350},
                        {1: 410, 10: 1400, 29: 1000, 37: 3000, 40: 350},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=2,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 260, 11: 500}, {1: 310, 11: 500}, page=4),
                    pages=[4],
                    supplement=2,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 260, 10: 500, 29: 1000},
                        {1: 310, 10: 500, 29: 1000},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=5,
                    ),
                    pages=[5],
                    supplement=2,
                ),
            ],
            pages=8,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                date(2026, 7, 1),
                1,
                1,
                supp1,
            ),
            (
                3,
                2026,
                "supplementary_budget",
                "2. Nachtrag 2026",
                SUPP2_SHA,
                8,
                date(2026, 12, 2),
                2,
                1,
                supp2,
            ),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire brigade"),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    assert res.out_dir is not None
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.income == 410

    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    # Breakdown items 4012000 & 4013000 must be absent for 2026, preserved for 2025 & 2027.
    items_2026 = [
        r
        for r in amounts
        if r["unit_slug"] == "produktbudget-530101" and r["item_no"] and r["fiscal_year"] == "2026"
    ]
    items_2025 = [
        r
        for r in amounts
        if r["unit_slug"] == "produktbudget-530101" and r["item_no"] and r["fiscal_year"] == "2025"
    ]
    assert items_2026 == []
    assert len(items_2025) == 2

    # Supplement 2 row 1 carries amount=310, supplement=2, replaced_amount_eur=200 (plan as first decided).
    it_row1 = next(
        r
        for r in amounts
        if r["unit_slug"] == "produktbudget-530101"
        and r["statement"] == "result"
        and r["part"] == "1"
        and r["row_no"] == "1"
        and r["item_no"] == ""
        and r["fiscal_year"] == "2026"
    )
    assert it_row1["amount_eur"] == "310"
    assert it_row1["supplement"] == "2"
    assert it_row1["replaced_amount_eur"] == "200"

    # Dropped items counted in manifest and reported in summary.
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["supplements"]) == 2
    assert manifest["supplements"][0]["dropped_items"] >= 4
    summary_text = format_release_summary(res)
    assert "dropped" in summary_text.lower()


def test_req5_holds_back_supplement_when_any_table_is_incomplete(tmp_path: Path) -> None:
    """Req 5: a single incomplete table holds the entire supplement back."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    bad_table = Table(
        "result",
        2026,
        Unit("Produkt", "11160", None, "Informationstechnik"),
        [],
        res_cols,
        _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
        pages=[4],
        problems=["page 4: unknown shape in unit"],
        supplement=1,
    )
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1550, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                bad_table,
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 200, 10: 650, 29: 1000},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    assert res.out_dir is not None
    # Plan released unchanged (no half-applied supplement).
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.expenses == 1400
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    supp_hb = [e for e in manifest["held_back"] if e.get("supplement") == 1]
    assert len(supp_hb) == 1
    assert "incomplete" in supp_hb[0]["reason"].lower()


def test_req5_holds_back_supplement_when_previous_differs_from_plan(tmp_path: Path) -> None:
    """Req 5: a matched unit whose previous differs from plan holds back supplement naming unit, row and both amounts."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)

    # Fire unit (12600 -> produktbudget-810101) prints previous row 11 = 888 instead of plan's 900.
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1388}, {1: 300, 11: 1450}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 100, 11: 888}, {1: 100, 11: 950}, page=6),
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire brigade"),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    assert res.out_dir is not None
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.expenses == 1400
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    supp_hb = [e for e in manifest["held_back"] if e.get("supplement") == 1]
    assert len(supp_hb) == 1
    reason = supp_hb[0]["reason"]
    assert "produktbudget-810101" in reason
    assert "11" in reason
    assert "888" in reason
    assert "900" in reason


def test_req5_holds_back_supplement_when_overall_result_or_financial_new_differs(
    tmp_path: Path,
) -> None:
    """Req 5: leaf sums in force differing from printed overall new column hold back supplement."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Overall financial plan prints row 29 new = 999 instead of 400 (leaves sum to 400).
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1550, 29: 999},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 200, 10: 650, 29: 400},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    assert res.out_dir is not None
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.expenses == 1400
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    supp_hb = [e for e in manifest["held_back"] if e.get("supplement") == 1]
    assert len(supp_hb) == 1
    reason = supp_hb[0]["reason"]
    assert "financial" in reason.lower()
    assert "29" in reason
    assert "999" in reason
    assert "400" in reason


def test_req3_partial_supplement_unit_applies_delta_preserving_unamended_sibling_product(
    tmp_path: Path,
) -> None:
    """Req 3/4: [[supplement_unit]] with partial=true applies delta to a combined plan unit."""
    # Combined unit produktbudget-810101 holds Brandschutz (900) + Katastrophenschutz (100) = 1000.
    plan = _base_plan_reading(fire_val=1000)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Supplement prints Brandschutz (12600) alone: row 11 900 -> 800 (-100), row 14 0 -> 100 (+100).
    # Overall new: row 11 = 500 + (1000 - 100) = 1400, row 14 = 100, row 17 = 1500.
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1500},
                        {1: 300, 11: 1400, 14: 100},
                        overall=True,
                        page=2,
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1500, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 100, 11: 900},
                        {1: 100, 11: 800, 14: 100},
                        use_27=True,
                        page=6,
                    ),
                    pages=[6],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 100, 10: 900},
                        {1: 100, 10: 800},
                        page=7,
                    ),
                    pages=[7],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire brigade"),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            statement="result",
            partial=True,
            unamended_rows=((11, 100),),
            reason="Plan combines 1.2.6.00 and 1.2.8.10",
        ),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            statement="financial",
            partial=True,
            unamended_rows=((10, 100),),
            reason="Plan combines 1.2.6.00 and 1.2.8.10",
        ),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    assert res.out_dir is not None
    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    by_key = {
        (
            r["unit_slug"],
            r["statement"],
            int(r["part"]),
            int(r["row_no"]),
            r["kind"],
            r["fiscal_year"],
        ): r
        for r in amounts
        if not r["item_no"]
    }
    # Combined unit preserves sibling 100: row 11 = 1000 - 100 = 900, row 14 = 0 + 100 = 100.
    assert by_key[("produktbudget-810101", "result", 1, 11, "plan", "2026")]["amount_eur"] == "900"
    assert (
        by_key[("produktbudget-810101", "result", 1, 11, "plan", "2026")]["replaced_amount_eur"]
        == "1000"
    )
    assert (
        by_key[("produktbudget-810101", "result", 1, 11, "plan", "2026")]["supplement_derived"]
        == "partial_delta"
    )
    assert by_key[("produktbudget-810101", "result", 1, 14, "plan", "2026")]["amount_eur"] == "100"
    assert by_key[("produktbudget-810101", "result", 1, 18, "plan", "2026")]["amount_eur"] == "1000"
    assert (
        by_key[("sachbereich-1", "result", 1, 11, "plan", "2026")]["supplement_derived"]
        == "upper_sum"
    )
    assert by_key[("sachbereich-1", "result", 1, 11, "plan", "2026")]["page"] == ""


def test_req5_holds_back_supplement_when_overall_result_new_differs(tmp_path: Path) -> None:
    """Req 5: leaf sums in force differing from printed overall result new column hold back supplement."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)

    # Overall result prints row 11 new = 1999 instead of 1550 (leaves sum to 1550).
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1999}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    assert res.out_dir is not None
    assert res.plans[0].plan_year_totals is not None
    assert res.plans[0].plan_year_totals.expenses == 1400
    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    supp_hb = [e for e in manifest["held_back"] if e.get("supplement") == 1]
    assert len(supp_hb) == 1
    reason = supp_hb[0]["reason"]
    assert "result" in reason.lower()
    assert "11" in reason
    assert "1999" in reason
    assert "1550" in reason


def _published_release_from_fake_db(fake_db: _FakeReleaseDB, label: str) -> Any:
    """Build a ``PublishedRelease`` directly from ``_FakeReleaseDB``'s published tables."""
    from haushalt.answers import (
        AmountRow,
        DocumentRow,
        DroppedItemRow,
        PublishedRelease,
        SupplementOverallRow,
        UnitRow,
    )
    from malenter.freeze import ReleaseRow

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
            supplement=None if len(r) <= 10 else r[10],
            source_date=None if len(r) <= 11 else r[11],
        )
        for r in fake_db._published_documents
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
        )
        for r in fake_db._published_units
    )
    amounts = tuple(
        AmountRow(
            ars=str(r[1]),
            plan_year=int(r[2]),
            statement=str(r[3]),
            unit_slug=str(r[4]),
            part=int(r[5]),
            position=int(r[6]),
            row_no=int(r[7]),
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
            supplement=None if len(r) <= 20 else r[20],
            replaced_amount_eur=None if len(r) <= 21 else r[21],
            replaced_document_sha256=None if len(r) <= 22 else r[22],
            replaced_page=None if len(r) <= 23 else r[23],
            supplement_derived=None if len(r) <= 24 else r[24],
        )
        for r in fake_db._published_amounts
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
            page=int(r[19]),
            supplement=int(r[20]),
            supplement_document_sha256=str(r[21]),
            supplement_page=r[22],
        )
        for r in fake_db._published_dropped_items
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
        for r in fake_db._published_supplement_overall
    )
    from dataclasses import replace

    from haushalt.answers import compute_lens_unit_checks
    from haushalt.caveats import compute_caveat_checks
    from haushalt.income import compute_income_checks
    from haushalt.schedules import reconcile_schedules
    from haushalt.series import (
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.statement_checks import (
        compute_accounts_column_checks,
        compute_cash_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    base = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label=label,
            released_at=NOW,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Musterstadt",
            note=None,
        ),
        documents=docs,
        units=units,
        amounts=amounts,
        dropped_items=dropped_items,
        supplement_overall=supplement_overall,
        profile=SCHLESWIG_HOLSTEIN,
    )
    return replace(
        base,
        income_checks=compute_income_checks(base),
        flow_checks=compute_flow_checks(base),
        investment_checks=compute_investment_checks(base),
        result_checks=compute_result_checks(base),
        supplement_checks=compute_supplement_checks(base),
        caveat_checks=compute_caveat_checks(base),
        lens_unit_checks=compute_lens_unit_checks(base),
        cash_checks=compute_cash_checks(base),
        accounts_column_checks=compute_accounts_column_checks(base),
        schedule_checks=reconcile_schedules((), profile=base.profile).checks,
    )


def _plan_2025_reading() -> MappedReading:
    res_cols = _plan_cols("result", 2025)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u_it = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    it_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 80, 6: 120, 7: 120}, 11: {5: 300, 6: 400, 7: 400}},
        page=12,
    )
    sb1_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 80, 6: 120, 7: 120}, 11: {5: 300, 6: 400, 7: 400}},
        page=10,
    )
    ov_res = _build_plan_rows(
        "result",
        res_cols,
        {1: {5: 80, 6: 120, 7: 120}, 11: {5: 300, 6: 400, 7: 400}},
        overall=True,
        page=5,
    )
    return map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2025,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    ov_res,
                    pages=[5],
                    overall=True,
                ),
                Table("result", 2025, sb1, [], res_cols, sb1_res, pages=[10]),
                Table("result", 2025, u_it, [sb1], res_cols, it_res, pages=[12]),
            ],
            pages=20,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )


def test_req6_frozen_answers_provenance_original_endpoints_and_other_year_byte_identity(
    tmp_path: Path,
) -> None:
    """Req 6: frozen answers carry in-force figures, replaced provenance, supplements, original views, and leave other years byte-identical."""
    import jsonschema

    from haushalt.freeze import freeze_release

    plan_2025_sha = "5" * 64
    plan_2025 = _plan_2025_reading()
    plan_2026 = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    supp_2026 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 300, 10: 1550, 29: 400, 37: 2000, 40: 350},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 200, 10: 650, 29: 400},
                        prev_commit={29: 300},
                        new_commit={29: 450},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 100, 10: 900, 37: 5000, 40: 400},
                        {1: 100, 10: 900, 37: 2000, 40: 350},
                        include_financing=True,
                        page=6,
                    ),
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    # 1. Release WITHOUT supplement (baseline for 2025 byte-identity & 2026 original comparison).
    db_base = _FakeReleaseDB(
        [
            (
                1,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                plan_2025_sha,
                20,
                None,
                None,
                None,
                plan_2025,
            ),
            (
                2,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                date(2026, 2, 18),
                None,
                None,
                plan_2026,
            ),
        ]
    )
    res_base = release(
        db_base,  # type: ignore[arg-type]
        _make_instance(tmp_path / "inst_base"),
        released_by="Tester",
        out_dir=tmp_path / "rel_base",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_base.released is True
    assert res_base.label is not None
    freeze_base = tmp_path / "freeze_base"
    freeze_release(_published_release_from_fake_db(db_base, res_base.label), freeze_base)

    # 2. Release WITH supplement 1 for 2026.
    db_supp = _FakeReleaseDB(
        [
            (
                1,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                plan_2025_sha,
                20,
                None,
                None,
                None,
                plan_2025,
            ),
            (
                2,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                date(2026, 2, 18),
                None,
                None,
                plan_2026,
            ),
            (
                3,
                2026,
                "supplementary_budget",
                "1. Nachtragshaushalt 2026",
                SUPP1_SHA,
                10,
                date(2026, 12, 2),
                1,
                2,
                supp_2026,
            ),
        ]
    )
    res_supp = release(
        db_supp,  # type: ignore[arg-type]
        _make_instance(tmp_path / "inst_supp"),
        released_by="Tester",
        out_dir=tmp_path / "rel_supp",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_supp.released is True
    assert res_supp.label is not None
    assert res_supp.out_dir is not None

    # Validate manifest.json against manifest.schema.json.
    manifest_schema = json.loads(
        Path("spec/release/haushalt/manifest.schema.json").read_text(encoding="utf-8")
    )
    manifest = json.loads((res_supp.out_dir / "manifest.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(manifest_schema).validate(manifest)
    assert manifest["supplements"] == [
        {
            "plan_year": 2026,
            "supplement": 1,
            "document": SUPP1_SHA,
            "title": "1. Nachtragshaushalt 2026",
            "source_date": "2026-12-02",
            "dropped_items": 2,
        }
    ]

    # Freeze and validate every answer against spec/api/haushalt.openapi.yaml.
    freeze_supp = tmp_path / "freeze_supp"
    freeze_release(_published_release_from_fake_db(db_supp, res_supp.label), freeze_supp)

    # Every frozen file for plan 2025 is byte-for-byte identical to the release without the supplement.
    p2025_base_dir = freeze_base / "v1" / "budget" / ARS / "plans" / "2025"
    p2025_supp_dir = freeze_supp / "v1" / "budget" / ARS / "plans" / "2025"
    assert (freeze_base / "v1" / "budget" / ARS / "plans" / "2025.json").read_bytes() == (
        freeze_supp / "v1" / "budget" / ARS / "plans" / "2025.json"
    ).read_bytes()
    base_2025_files = sorted(p.relative_to(p2025_base_dir) for p in p2025_base_dir.rglob("*.json"))
    supp_2025_files = sorted(p.relative_to(p2025_supp_dir) for p in p2025_supp_dir.rglob("*.json"))
    assert supp_2025_files == base_2025_files
    for rel_path in base_2025_files:
        assert (p2025_supp_dir / rel_path).read_bytes() == (p2025_base_dir / rel_path).read_bytes()

    # Budget overview carries YearSource.supplement for 2026 (absent for 2025) and PlanSummary.supplements.
    budget = json.loads((freeze_supp / "v1" / "budget" / f"{ARS}.json").read_text(encoding="utf-8"))
    plans_by_year = {p["plan_year"]: p for p in budget["plans"]}
    assert "supplements" not in plans_by_year[2025]
    assert plans_by_year[2026]["supplements"] == [
        {
            "number": 1,
            "title": "1. Nachtragshaushalt 2026",
            "official_url": f"https://example.invalid/{SUPP1_SHA[:8]}.pdf",
            "sha256": SUPP1_SHA,
            "pages": 10,
            "source_date": "2026-12-02",
        }
    ]
    years_by_fy = {y["fiscal_year"]: y for y in budget["years"]}
    assert years_by_fy[2026]["best"]["supplement"] == 1
    assert years_by_fy[2026]["best"]["totals"]["expenses"] == 1550
    assert years_by_fy[2026]["best"]["totals"]["replaced"]["expenses"] == 1400
    assert "supplement" not in years_by_fy[2025]["best"]

    # listDocuments includes the supplementary budget with supplement=1 and source_date.
    docs_payload = json.loads(
        (freeze_supp / "v1" / "budget" / ARS / "documents.json").read_text(encoding="utf-8")
    )
    supp_doc = next(d for d in docs_payload["documents"] if d["sha256"] == SUPP1_SHA)
    assert supp_doc["kind"] == "supplementary_budget"
    assert supp_doc["supplement"] == 1
    assert supp_doc["source_date"] == "2026-12-02"

    # getOriginalPlan and getOriginalLens reproduce the original 2026 decision.
    orig_plan = json.loads(
        (freeze_supp / "v1" / "budget" / ARS / "plans" / "2026" / "original.json").read_text(
            encoding="utf-8"
        )
    )
    base_plan = json.loads(
        (freeze_base / "v1" / "budget" / ARS / "plans" / "2026.json").read_text(encoding="utf-8")
    )
    assert orig_plan == base_plan

    for lens in ("task", "department"):
        orig_lens = json.loads(
            (
                freeze_supp
                / "v1"
                / "budget"
                / ARS
                / "plans"
                / "2026"
                / "original"
                / "lenses"
                / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        base_lens = json.loads(
            (
                freeze_base / "v1" / "budget" / ARS / "plans" / "2026" / "lenses" / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        assert [n["id"] for n in orig_lens["nodes"]] == [n["id"] for n in base_lens["nodes"]]
        for o_node, b_node in zip(orig_lens["nodes"], base_lens["nodes"], strict=True):
            assert o_node["figures"] == b_node["figures"]
            assert o_node["financial"] == b_node["financial"]
            assert o_node["kinds"] == b_node["kinds"]
            assert [
                (k["row"], k["sign"], k["feeds"], k["amounts"]) for k in o_node["financial_kinds"]
            ] == [
                (k["row"], k["sign"], k["feeds"], k["amounts"]) for k in b_node["financial_kinds"]
            ]

    # In-force lens carries updated borrowing/repayment and replaced provenance.
    task_lens = json.loads(
        (freeze_supp / "v1" / "budget" / ARS / "plans" / "2026" / "lenses" / "task.json").read_text(
            encoding="utf-8"
        )
    )
    root_node = task_lens["nodes"][0]
    fin_2026 = next(
        f for f in root_node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert fin_2026["investing_out"] == 400
    assert fin_2026["borrowing"] == 2000
    assert fin_2026["repayment"] == 350
    assert fin_2026["replaced"]["investing_out"] == 1000
    assert fin_2026["replaced"]["borrowing"] == 5000
    assert fin_2026["replaced"]["repayment"] == 400
    assert fin_2026["replaced"]["supplement"] == 1
    assert fin_2026["replaced"]["document_sha256"] == PLAN_SHA
    assert fin_2026["replaced"]["supplement_document_sha256"] == SUPP1_SHA

    # Non-supplemented columns (2025 previous_plan, 2027 planning) keep derived borrowing/repayment intact!
    fin_2025 = next(
        f
        for f in root_node["financial"]
        if f["fiscal_year"] == 2025 and f["role"] == "previous_plan"
    )
    assert fin_2025["borrowing"] == 1000
    assert fin_2025["repayment"] == 200
    assert "replaced" not in fin_2025

    # getUnit keeps base plan document, names supplements, and puts replaced provenance on changed lines.
    it_unit = json.loads(
        (
            freeze_supp
            / "v1"
            / "budget"
            / ARS
            / "plans"
            / "2026"
            / "units"
            / "produktbudget-530101.json"
        ).read_text(encoding="utf-8")
    )
    assert it_unit["document"]["sha256"] == PLAN_SHA
    assert len(it_unit["supplements"]) == 1
    res_table = next(t for t in it_unit["tables"] if t["statement"] == "result")
    row11 = next(ln for ln in res_table["lines"] if ln["row"] == 11 and ln["item"] is None)
    assert row11["amounts"] == [400, 650, 500]
    assert row11["replaced"][0] is None
    assert row11["replaced"][1] == {
        "amount_eur": 500,
        "document_sha256": PLAN_SHA,
        "page": 12,
        "supplement": 1,
        "supplement_document_sha256": SUPP1_SHA,
        "supplement_page": 4,
    }
    assert row11["replaced"][2] is None


def test_m1_holds_back_supplement_when_overall_plans_not_read(tmp_path: Path) -> None:
    """M1: a supplement with no overall result/financial tables must be held back, never applied."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)

    # Supplement carries only a partial result table — neither overall result nor overall financial plan.
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    plan_summary = res.plans[0]
    assert plan_summary.applied_supplements == ()
    assert len(plan_summary.held_back_supplements) == 1
    assert "overall result" in plan_summary.held_back_supplements[0].reason.lower()
    assert plan_summary.plan_year_totals is not None
    assert plan_summary.plan_year_totals.expenses == 1400


def test_m1_holds_back_supplement_when_overall_financial_plan_not_read(tmp_path: Path) -> None:
    """M1: a supplement missing its overall financial plan must be held back."""
    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)

    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    plan_summary = res.plans[0]
    assert plan_summary.applied_supplements == ()
    assert len(plan_summary.held_back_supplements) == 1
    assert "overall financial" in plan_summary.held_back_supplements[0].reason.lower()
    assert plan_summary.plan_year_totals is not None
    assert plan_summary.plan_year_totals.expenses == 1400


def test_m2_partial_supplement_unit_holds_back_on_unexplained_previous_deviation(
    tmp_path: Path,
) -> None:
    """M2: a partial [[supplement_unit]] entry must still verify previous against declared unamended rows."""
    plan = _base_plan_reading(fire_val=1000)
    res_cols = _supp_result_cols(2026)

    # Plan unit 810101 has row 11 = 1000; supplement prints previous = 900 (deviation of 100)
    # without declaring any unamended sibling rows -> must hold back naming unit, row, and amounts.
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1500}, {1: 300, 11: 1400, 14: 100}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1500, 29: 1000},
                        {1: 300, 10: 1500, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 100, 11: 900}, {1: 100, 11: 800, 14: 100}, page=6),
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            statement="result",
            partial=True,
            reason="Unexplained previous deviation must hold back",
        ),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    plan_summary = res.plans[0]
    assert plan_summary.applied_supplements == ()
    assert len(plan_summary.held_back_supplements) == 1
    reason = plan_summary.held_back_supplements[0].reason
    assert "produktbudget-810101" in reason
    assert "11" in reason
    assert "900" in reason
    assert "1000" in reason


def test_m2_partial_cell_provenance_is_marked_derived(tmp_path: Path) -> None:
    """M2: a figure computed via partial = true marks its provenance as derived: true."""
    from haushalt.answers import get_unit

    plan = _base_plan_reading(fire_val=900)
    res_cols = _supp_result_cols(2026)

    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1300, 14: 100}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 100, 11: 900}, {1: 100, 11: 800, 14: 100}, page=6),
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            statement="result",
            partial=True,
            reason="Partial delta provenance check",
        ),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released is True
    assert res.label is not None
    pub = _published_release_from_fake_db(fake_db, res.label)
    unit_detail = get_unit(pub, ARS, 2026, "produktbudget-810101")
    res_table = next(t for t in unit_detail["tables"] if t["statement"] == "result")
    row11 = next(ln for ln in res_table["lines"] if ln["row"] == 11 and ln["item"] is None)
    assert row11["replaced"][1]["derived"] is True


def test_l3_summed_upper_unit_uses_null_supplement_page_and_derived_true(tmp_path: Path) -> None:
    """L3: summed intermediate upper units (Sachbereich) carry supplement_page=None and derived=True."""
    from haushalt.answers import get_lens

    plan = _base_plan_reading()
    res_cols = _supp_result_cols(2026)

    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True
    assert res.label is not None
    pub = _published_release_from_fake_db(fake_db, res.label)
    dept = get_lens(pub, ARS, 2026, "department")
    by_id = {n["id"]: n for n in dept["nodes"]}

    sb_2026 = next(
        f
        for f in by_id["sachbereich-1"]["figures"]
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert sb_2026["replaced"]["supplement_page"] is None
    assert sb_2026["replaced"]["derived"] is True

    # Leaf and Gesamthaushalt keep their real printed supplement page and omit derived.
    leaf_2026 = next(
        f
        for f in by_id["produktbudget-530101"]["figures"]
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert leaf_2026["replaced"]["supplement_page"] == 4
    assert "derived" not in leaf_2026["replaced"]


def test_l4_original_lens_matches_unsupplemented_financing_row_labels(tmp_path: Path) -> None:
    """L4: getOriginalLens matches the unsupplemented lens verbatim including financing row labels."""
    from haushalt.answers import get_lens, get_original_lens

    plan = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    supp_fin_rows = _build_supp_fin_rows(
        {1: 100, 10: 900, 37: 5000, 40: 400},
        {1: 100, 10: 900, 37: 2000, 40: 350},
        include_financing=True,
        page=6,
    )
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1400}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 300, 10: 1400, 29: 1000, 37: 2000, 40: 350},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    supp_fin_rows,
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    db_base = _FakeReleaseDB(
        [(1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan)]
    )
    res_base = release(
        db_base,  # type: ignore[arg-type]
        _make_instance(tmp_path / "base"),
        released_by="Tester",
        out_dir=tmp_path / "rel_base",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_base.released and res_base.label is not None

    db_supp = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res_supp = release(
        db_supp,  # type: ignore[arg-type]
        _make_instance(tmp_path / "supp"),
        released_by="Tester",
        out_dir=tmp_path / "rel_supp",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_supp.released and res_supp.label is not None

    pub_base = _published_release_from_fake_db(db_base, res_base.label)
    pub_supp = _published_release_from_fake_db(db_supp, res_supp.label)
    assert get_original_lens(pub_supp, ARS, 2026, "task") == get_lens(pub_base, ARS, 2026, "task")
    assert get_original_lens(pub_supp, ARS, 2026, "department") == get_lens(
        pub_base, ARS, 2026, "department"
    )


def test_l5_supplement_of_unreleased_plan_is_reported_held_back(tmp_path: Path) -> None:
    """L5: when a base plan fails its structure check, its loaded supplements are reported held back."""
    res_cols = _plan_cols("result", 2026)
    supp_cols = _supp_result_cols(2026)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u_a = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")

    # Broken plan: Sachbereich prints 9999 instead of leaf's 500 -> structure check fails.
    broken_plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    sb1,
                    [],
                    res_cols,
                    _build_plan_rows("result", res_cols, {1: {6: 100}, 11: {6: 9999}}, page=10),
                    pages=[10],
                ),
                Table(
                    "result",
                    2026,
                    u_a,
                    [sb1],
                    res_cols,
                    _build_plan_rows("result", res_cols, {1: {6: 100}, 11: {6: 500}}, page=11),
                    pages=[11],
                ),
            ],
            pages=20,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    supp_cols,
                    _build_supp_result_rows(
                        {1: 100, 11: 500}, {1: 100, 11: 600}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                20,
                None,
                None,
                None,
                broken_plan,
            ),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp,
            ),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is False
    plan_summary = res.plans[0]
    assert plan_summary.released is False
    assert len(plan_summary.held_back_supplements) == 1
    assert plan_summary.held_back_supplements[0].supplement == 1
    assert "not released" in plan_summary.held_back_supplements[0].reason.lower()
    summary_text = format_release_summary(res)
    assert "supplements held back" in summary_text
    assert "1. Nachtrag 2026" in summary_text


def test_r2_m1_dropped_items_keep_replaced_provenance_in_get_unit(tmp_path: Path) -> None:
    """Review 2 M1: dropped plan items remain omitted from amounts.csv but carry replaced provenance in getUnit."""
    from haushalt.answers import get_unit

    plan = _base_plan_reading(with_detailed_items=True)
    res_cols = _supp_result_cols(2026)

    # Supplement 1 reprints IT row 1 (200 -> 260) without its breakdown items 4012000 (80) & 4013000 (120).
    supp1 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 360, 11: 1400}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1400, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 260, 11: 500}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    db_base = _FakeReleaseDB(
        [(1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan)]
    )
    res_base = release(
        db_base,  # type: ignore[arg-type]
        _make_instance(tmp_path / "base"),
        released_by="Tester",
        out_dir=tmp_path / "rel_base",
        released_at=NOW,
        corrections=(),
    )
    assert res_base.released and res_base.label is not None
    unit_base = get_unit(
        _published_release_from_fake_db(db_base, res_base.label),
        ARS,
        2026,
        "produktbudget-530101",
    )

    db_supp = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp1),
        ]
    )
    res_supp = release(
        db_supp,  # type: ignore[arg-type]
        _make_instance(tmp_path / "supp"),
        released_by="Tester",
        out_dir=tmp_path / "rel_supp",
        released_at=NOW,
        corrections=(),
    )
    assert res_supp.released and res_supp.label is not None and res_supp.out_dir is not None

    # Req 4: dropped 2026 item cells are NOT carried into amounts.csv figures in force.
    amounts = _read_csv_dicts(res_supp.out_dir / "amounts.csv")
    assert [
        r
        for r in amounts
        if r["unit_slug"] == "produktbudget-530101" and r["item_no"] and r["fiscal_year"] == "2026"
    ] == []

    # Req 6 / M1: getUnit shows amounts[1]=None in force AND carries replaced provenance for dropped items,
    # so in-force amounts + replaced reconstruct every line of the unsupplemented getUnit answer.
    unit_supp = get_unit(
        _published_release_from_fake_db(db_supp, res_supp.label),
        ARS,
        2026,
        "produktbudget-530101",
    )
    det_supp = next(t for t in unit_supp["tables"] if t["statement"] == "result" and t["detailed"])
    det_base = next(t for t in unit_base["tables"] if t["statement"] == "result" and t["detailed"])

    item_4012 = next(ln for ln in det_supp["lines"] if ln["item"] == "4012000")
    assert item_4012["amounts"] == [40, None, 80]
    assert "replaced" in item_4012
    assert item_4012["replaced"][1] == {
        "amount_eur": 80,
        "document_sha256": PLAN_SHA,
        "page": 14,
        "supplement": 1,
        "supplement_document_sha256": SUPP1_SHA,
        "supplement_page": 4,
    }

    reconstructed = {
        (ln["row"], ln["item"]): [
            rep["amount_eur"] if (rep is not None) else amt
            for amt, rep in zip(
                ln["amounts"],
                ln.get("replaced", [None] * len(ln["amounts"])),
                strict=True,
            )
        ]
        for ln in det_supp["lines"]
    }
    expected = {(ln["row"], ln["item"]): ln["amounts"] for ln in det_base["lines"]}
    assert reconstructed == expected


def test_r2_l2_upper_sum_and_reprinted_leaf_keep_earlier_supplement_attribution(
    tmp_path: Path,
) -> None:
    """Review 2 L2: supplement 2 must not overwrite supplement 1 attribution on unchanged upper sums or reprinted leaves."""
    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)
    sb1 = Unit("Sachbereich", "1", None, "Verwaltung")
    sb2 = Unit("Sachbereich", "2", None, "Sicherheit")
    u_a = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    u_b = Unit("Produktbudget", "810101", "1.2.6.00", "Brandschutz")

    a_res = _build_plan_rows("result", res_cols, {1: {6: 200}, 11: {6: 500}}, page=11)
    b_res = _build_plan_rows("result", res_cols, {1: {6: 100}, 11: {6: 900}}, page=12)
    sb1_res = _build_plan_rows("result", res_cols, {1: {6: 200}, 11: {6: 500}}, page=10)
    sb2_res = _build_plan_rows("result", res_cols, {1: {6: 100}, 11: {6: 900}}, page=15)
    ov_res = _build_plan_rows(
        "result", res_cols, {1: {6: 300}, 11: {6: 1400}}, overall=True, page=5
    )
    a_fin = _build_plan_rows("financial", fin_cols, {1: {6: 200}, 10: {6: 500}}, page=21)
    b_fin = _build_plan_rows("financial", fin_cols, {1: {6: 100}, 10: {6: 900}}, page=22)

    plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    ov_res,
                    pages=[5],
                    overall=True,
                ),
                Table("result", 2026, sb1, [], res_cols, sb1_res, pages=[10]),
                Table("result", 2026, u_a, [sb1], res_cols, a_res, pages=[11]),
                Table("result", 2026, sb2, [], res_cols, sb2_res, pages=[15]),
                Table("result", 2026, u_b, [sb2], res_cols, b_res, pages=[12]),
                Table("financial", 2026, u_a, [sb1], fin_cols, a_fin, pages=[21]),
                Table("financial", 2026, u_b, [sb2], fin_cols, b_fin, pages=[22]),
            ],
            pages=30,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    s_res_cols = _supp_result_cols(2026)
    # Supplement 1 changes ONLY u_a row 11 (500 -> 650).
    supp1 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400}, {1: 300, 10: 1400}, overall=True, page=3
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 650}, page=4),
                    pages=[4],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Supplement 2 changes ONLY u_b row 11 (900 -> 950) and reprints u_a with unchanged row 11 (650 -> 650).
    supp2 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1550}, {1: 300, 11: 1600}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=2,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400}, {1: 300, 10: 1400}, overall=True, page=3
                    ),
                    pages=[3],
                    supplement=2,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 200, 11: 650}, {1: 200, 11: 650}, page=5),
                    pages=[5],
                    supplement=2,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 100, 11: 900}, {1: 100, 11: 950}, page=6),
                    pages=[6],
                    supplement=2,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp1),
            (3, 2026, "supplementary_budget", "2. Nachtrag 2026", SUPP2_SHA, 10, None, 2, 1, supp2),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(),
    )
    assert res.released is True and res.out_dir is not None
    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    by_unit_row = {
        (r["unit_slug"], int(r["row_no"])): r
        for r in amounts
        if r["statement"] == "result" and r["kind"] == "plan" and r["fiscal_year"] == "2026"
    }

    # sachbereich-1 and produktbudget-530101 did NOT change in supplement 2 -> must keep supplement 1!
    assert by_unit_row[("sachbereich-1", 11)]["amount_eur"] == "650"
    assert by_unit_row[("sachbereich-1", 11)]["supplement"] == "1"
    assert by_unit_row[("sachbereich-1", 11)]["document_sha256"] == SUPP1_SHA

    assert by_unit_row[("produktbudget-530101", 11)]["amount_eur"] == "650"
    assert by_unit_row[("produktbudget-530101", 11)]["supplement"] == "1"
    assert by_unit_row[("produktbudget-530101", 11)]["document_sha256"] == SUPP1_SHA

    # sachbereich-2 changed in supplement 2 -> attributed to supplement 2.
    assert by_unit_row[("sachbereich-2", 11)]["amount_eur"] == "950"
    assert by_unit_row[("sachbereich-2", 11)]["supplement"] == "2"
    assert by_unit_row[("sachbereich-2", 11)]["document_sha256"] == SUPP2_SHA


def _append_overall_mapped_rows(
    mapped: MappedReading,
    statement: str,
    rows: Sequence[tuple[int, str, tuple[str, ...], dict[int, int]]],
) -> MappedReading:
    """Append synthetic rows to the ``Gesamthaushalt`` table of ``statement``."""
    from dataclasses import replace

    from haushalt.load import MappedAmount, MappedLine

    tables = list(mapped.tables)
    for idx, tbl in enumerate(tables):
        if mapped.units[tbl.unit_index].level != "Gesamthaushalt" or tbl.statement != statement:
            continue
        col_template = {}
        for ln in tbl.lines:
            for a in ln.amounts:
                col_template.setdefault(a.column_no, a)
        pos = max(ln.position for ln in tbl.lines)
        new_lines = list(tbl.lines)
        for rn, label, groups, by_col in rows:
            pos += 1
            amts = tuple(
                MappedAmount(
                    column_no=c.column_no,
                    kind=c.kind,
                    fiscal_year=c.fiscal_year,
                    amount_eur=by_col[c.column_no],
                    supplement_part=c.supplement_part,
                )
                for c in sorted(col_template.values(), key=lambda c: c.column_no)
                if c.column_no in by_col
            )
            new_lines.append(
                MappedLine(
                    position=pos,
                    row_no=rn,
                    item_no=None,
                    breakdown=None,
                    is_total=rn in (24, 25, 44, 48),
                    account_groups=groups,
                    label=label,
                    page=tbl.lines[0].page,
                    amounts=amts,
                )
            )
        tables[idx] = replace(tbl, lines=tuple(new_lines))
    return replace(mapped, tables=tuple(tables))


def _with_overall_financial_table(
    plan: MappedReading,
    extra_cash_rows: Sequence[tuple[int, str, tuple[str, ...], dict[int, int]]] = (),
) -> MappedReading:
    """Splice an overall financial table matching plan financial leaves into ``plan``."""
    from dataclasses import replace

    fin_cols = _plan_cols("financial", 2026)
    rows = _build_plan_rows("financial", fin_cols, {}, overall=True, page=6)
    leaf_tables = [t for t in plan.tables if t.statement == "financial"]
    sums: dict[tuple[int, int], int] = {}
    for t in leaf_tables:
        for ln in t.lines:
            if ln.item_no is None:
                for a in ln.amounts:
                    sums[(ln.row_no, a.column_no)] = (
                        sums.get((ln.row_no, a.column_no), 0) + a.amount_eur
                    )
    for rn, row in rows.items():
        row.amounts = {c.number: sums.get((rn, c.number), 0) for c in fin_cols}
    ov = map_reading(
        Reading(
            tables=[
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    fin_cols,
                    rows,
                    pages=[6],
                    overall=True,
                )
            ],
            pages=30,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    ov_unit_idx = next(i for i, u in enumerate(plan.units) if u.level == "Gesamthaushalt")
    with_ov = replace(plan, tables=(*plan.tables, replace(ov.tables[0], unit_index=ov_unit_idx)))
    if extra_cash_rows:
        with_ov = _append_overall_mapped_rows(with_ov, "financial", extra_cash_rows)
    return with_ov


def _r3_base_supp() -> MappedReading:
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)
    return map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 380, 11: 1550}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 380, 10: 1550, 29: 400},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 200, 11: 500}, {1: 200, 11: 650}, use_27=True, page=4
                    ),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 200, 10: 650, 29: 400},
                        prev_commit={29: 300},
                        new_commit={29: 450},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 100, 11: 900}, {1: 180, 11: 900}, use_27=True, page=6
                    ),
                    pages=[6],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows({1: 100, 10: 900}, {1: 180, 10: 900}, page=7),
                    pages=[7],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )


def test_r3_h1_overall_result_rows_23_to_25_matched_by_role_and_set_in_force(
    tmp_path: Path,
) -> None:
    """Review 3 H1: 24-row plan overall result matched by statutory role against 25-row supplement."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900)
    plan = _append_overall_mapped_rows(
        plan,
        "result",
        [
            (23, "Inanspruchnahme der Ausgleichsrücklage", ("49",), {5: 0, 6: 0, 7: 0}),
            (
                24,
                "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage (= Zeilen 22 und 23)",
                (),
                {5: -1050, 6: -1100, 7: -1100},
            ),
        ],
    )
    supp = _append_overall_mapped_rows(
        _r3_base_supp(),
        "result",
        [
            (23, "Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO", ("59",), {4: 0, 7: 0}),
            (24, "Inanspruchnahme der Ausgleichsrücklage", ("49",), {4: 0, 7: 0}),
            (
                25,
                "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage und Veranschl. von globalen Minderaufw.",
                (),
                {4: -1100, 6: 70, 7: -1170},
            ),
        ],
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released and res.out_dir is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements
    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    ov_2026 = [
        r
        for r in amounts
        if r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "result"
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    ]
    row24 = next(r for r in ov_2026 if int(r["row_no"]) == 24)
    assert row24["amount_eur"] == "-1170"
    assert row24["supplement"] == "1"
    assert row24["replaced_amount_eur"] == "-1100"
    # Supplement's 0-EUR row 23 (Glob. Minderaufw.) is carried with supplement provenance.
    glob_row = next(r for r in ov_2026 if "Minderaufw" in r["label"])
    assert glob_row["amount_eur"] == "0"
    assert glob_row["supplement"] == "1"
    assert glob_row["document_sha256"] == SUPP1_SHA


def test_r3_h1_overall_result_row_24_updated_when_supplement_omits_closing_rows(
    tmp_path: Path,
) -> None:
    """Review 3 H1 (reviewer fixture): plan rows 23/24 recompute in force even when supplement prints 1..22 only."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900)
    plan = _append_overall_mapped_rows(
        plan,
        "result",
        [
            (23, "Zeile 23", (), {5: 0, 6: 0, 7: 0}),
            (24, "Zeile 24", (), {5: -1050, 6: -1100, 7: -1100}),
        ],
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                _r3_base_supp(),
            ),
        ]
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released and res.out_dir is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements
    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    by_row = {
        int(r["row_no"]): r
        for r in amounts
        if r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "result"
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    }
    assert by_row[22]["amount_eur"] == "-1170"
    assert by_row[24]["amount_eur"] == "-1170"
    assert by_row[24]["supplement"] == "1"


def test_r3_h1_holds_back_on_nonzero_unplaceable_or_mismatched_overall_closing_row(
    tmp_path: Path,
) -> None:
    """Review 3 H1: non-zero unplaceable row 23 or inconsistent row 25 holds the supplement back."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900)
    plan = _append_overall_mapped_rows(
        plan,
        "result",
        [
            (23, "Inanspruchnahme der Ausgleichsrücklage", ("49",), {5: 0, 6: 0, 7: 0}),
            (
                24,
                "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage",
                (),
                {5: -1050, 6: -1100, 7: -1100},
            ),
        ],
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    # Case A: non-zero Glob. Minderaufw. (50) with no matching plan row -> hold back!
    supp_nonzero = _append_overall_mapped_rows(
        _r3_base_supp(),
        "result",
        [
            (23, "Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO", ("59",), {4: 0, 5: 50, 7: 50}),
            (24, "Inanspruchnahme der Ausgleichsrücklage", ("49",), {4: 0, 7: 0}),
            (25, "Jahresergebnis unter Inanspruchnahme", (), {4: -1100, 7: -1220}),
        ],
    )
    db_a = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp_nonzero,
            ),
        ]
    )
    res_a = release(
        db_a,  # type: ignore[arg-type]
        _make_instance(tmp_path / "a"),
        released_by="Tester",
        out_dir=tmp_path / "out_a",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_a.plans[0].applied_supplements == ()
    assert len(res_a.plans[0].held_back_supplements) == 1

    # Case B: row 25 printed new = -9999 contradicts row 22 (-1170) - row 23 (0) + row 24 (0) -> hold back!
    supp_bad25 = _append_overall_mapped_rows(
        _r3_base_supp(),
        "result",
        [
            (23, "Glob. Minderaufw. nach § 26 Abs. 1 Satz 3 GemHVO", ("59",), {4: 0, 7: 0}),
            (24, "Inanspruchnahme der Ausgleichsrücklage", ("49",), {4: 0, 7: 0}),
            (25, "Jahresergebnis unter Inanspruchnahme", (), {4: -1100, 7: -9999}),
        ],
    )
    db_b = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp_bad25,
            ),
        ]
    )
    res_b = release(
        db_b,  # type: ignore[arg-type]
        _make_instance(tmp_path / "b"),
        released_by="Tester",
        out_dir=tmp_path / "out_b",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_b.plans[0].applied_supplements == ()
    assert len(res_b.plans[0].held_back_supplements) == 1
    assert "25" in res_b.plans[0].held_back_supplements[0].reason


def test_r3_m1_overall_financial_cash_rows_44_to_48_keep_plan_or_take_supplement_new(
    tmp_path: Path,
) -> None:
    """Review 3 M1: overall financial cash rows 44-48 never become 0 from leaf sums."""
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )
    # Part 1 (reviewer fixture): plan prints row 45 = 1000, supplement omits 44..48 -> keeps 1000.
    plan1 = _with_overall_financial_table(
        _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900),
        extra_cash_rows=[(45, "Finanzmittelbestand am Anfang", (), {5: 1000, 6: 1000, 8: 1000})],
    )
    db1 = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan1),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                _r3_base_supp(),
            ),
        ]
    )
    res1 = release(
        db1,  # type: ignore[arg-type]
        _make_instance(tmp_path / "p1"),
        released_by="Tester",
        out_dir=tmp_path / "out1",
        released_at=NOW,
        corrections=corrs,
    )
    assert res1.released and res1.out_dir is not None
    assert res1.plans[0].applied_supplements, res1.plans[0].held_back_supplements
    amounts1 = _read_csv_dicts(res1.out_dir / "amounts.csv")
    row45_1 = next(
        r
        for r in amounts1
        if r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "financial"
        and int(r["row_no"]) == 45
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    )
    assert row45_1["amount_eur"] == "1000"
    assert row45_1["supplement"] == ""

    # Part 2: supplement prints rows 44..48 (36=-1570, 43=0 -> 44=-1570; 45=1200; 46=0; 47=0; 48=-370).
    plan2 = _with_overall_financial_table(
        _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900),
        extra_cash_rows=[
            (44, "Finanzmittelsaldo", (), {5: -1050, 6: -2100, 8: -1100}),
            (45, "Finanzmittelbestand am Anfang", (), {5: 1000, 6: 1000, 8: 1000}),
            (46, "Anfangsbestand Kassenkredite", ("332",), {5: 0, 6: 0, 8: 0}),
            (47, "Endbestand Kassenkredite", ("332",), {5: 0, 6: 0, 8: 0}),
            (48, "Finanzmittelbestand zum Ende", (), {5: -50, 6: -1100, 8: -100}),
        ],
    )
    supp2 = _append_overall_mapped_rows(
        _r3_base_supp(),
        "financial",
        [
            (44, "Finanzmittelsaldo", (), {4: -2100, 5: 530, 7: -1570}),
            (45, "Finanzmittelbestand am Anfang", (), {4: 1000, 5: 200, 7: 1200}),
            (46, "Anfangsbestand Kassenkredite", ("332",), {4: 0, 7: 0}),
            (47, "Endbestand Kassenkredite", ("332",), {4: 0, 7: 0}),
            (48, "Finanzmittelbestand zum Ende", (), {4: -1100, 5: 730, 7: -370}),
        ],
    )
    db2 = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan2),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp2,
            ),
        ]
    )
    res2 = release(
        db2,  # type: ignore[arg-type]
        _make_instance(tmp_path / "p2"),
        released_by="Tester",
        out_dir=tmp_path / "out2",
        released_at=NOW,
        corrections=corrs,
    )
    assert res2.released and res2.out_dir is not None
    assert res2.plans[0].applied_supplements, res2.plans[0].held_back_supplements
    by_row2 = {
        int(r["row_no"]): r
        for r in _read_csv_dicts(res2.out_dir / "amounts.csv")
        if r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "financial"
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    }
    assert by_row2[44]["amount_eur"] == "-1570"
    assert by_row2[45]["amount_eur"] == "1200"
    assert by_row2[45]["replaced_amount_eur"] == "1000"
    assert by_row2[48]["amount_eur"] == "-370"
    assert by_row2[48]["replaced_amount_eur"] == "-1100"

    # Part 3: mismatched row 48 in supplement (9999 instead of -370) -> held back!
    supp_bad48 = _append_overall_mapped_rows(
        _r3_base_supp(),
        "financial",
        [
            (44, "Finanzmittelsaldo", (), {4: -2100, 5: 530, 7: -1570}),
            (45, "Finanzmittelbestand am Anfang", (), {4: 1000, 5: 200, 7: 1200}),
            (46, "Anfangsbestand Kassenkredite", ("332",), {4: 0, 7: 0}),
            (47, "Endbestand Kassenkredite", ("332",), {4: 0, 7: 0}),
            (48, "Finanzmittelbestand zum Ende", (), {4: -1100, 5: 11099, 7: 9999}),
        ],
    )
    db3 = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan2),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp_bad48,
            ),
        ]
    )
    res3 = release(
        db3,  # type: ignore[arg-type]
        _make_instance(tmp_path / "p3"),
        released_by="Tester",
        out_dir=tmp_path / "out3",
        released_at=NOW,
        corrections=corrs,
    )
    assert res3.plans[0].applied_supplements == ()
    assert len(res3.plans[0].held_back_supplements) == 1
    assert "48" in res3.plans[0].held_back_supplements[0].reason


def test_r3_l2_supplement_unit_note_and_derived_cells_in_manifest(tmp_path: Path) -> None:
    """Review 3 L2: German note and every partial_delta cell appear in manifest.json."""
    plan_mapped = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=910)
    supp_res_cols = _supp_result_cols(2026)
    supp_fin_cols = _supp_fin_cols(2026)
    supp_tables = [
        Table(
            statement="result",
            year=2026,
            unit=Unit("", None, None, ""),
            parents=[],
            columns=supp_res_cols,
            rows=_build_supp_result_rows({1: 300, 11: 1410}, {1: 300, 11: 1460}, overall=True),
            pages=[2],
            supplement=1,
            overall=True,
        ),
        Table(
            statement="financial",
            year=2026,
            unit=Unit("", None, None, ""),
            parents=[],
            columns=supp_res_cols,
            rows=_build_supp_fin_rows(
                {1: 300, 10: 1410, 29: 1000}, {1: 300, 10: 1460, 29: 1000}, overall=True
            ),
            pages=[3],
            supplement=1,
            overall=True,
        ),
        Table(
            statement="result",
            year=2026,
            unit=Unit("Produkt", "12600", None, "Brandschutz"),
            parents=[],
            columns=supp_res_cols,
            rows=_build_supp_result_rows({1: 100, 11: 900}, {1: 100, 11: 950}, use_27=True),
            pages=[4],
            supplement=1,
        ),
        Table(
            statement="financial",
            year=2026,
            unit=Unit("Produkt", "12600", None, "Brandschutz"),
            parents=[],
            columns=supp_fin_cols,
            rows=_build_supp_fin_rows({1: 100, 10: 900}, {1: 100, 10: 950}),
            pages=[5],
            supplement=1,
        ),
    ]
    supp_mapped = map_reading(Reading(tables=supp_tables, pages=6), profile=SCHLESWIG_HOLSTEIN)
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            statement="result",
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            partial=True,
            unamended_rows=((11, 10),),
            reason="Combined plan unit; 10 EUR belongs to sibling product",
            note="Nur der Brandschutz wird geändert; 10 EUR bleiben wie geplant.",
            note_en="Only fire protection is amended; €10 stay as planned.",
        ),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            statement="financial",
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            partial=True,
            unamended_rows=((10, 10),),
            reason="Combined plan unit; 10 EUR belongs to sibling product",
            note="Nur der Brandschutz wird geändert; 10 EUR bleiben wie geplant.",
            note_en="Only fire protection is amended; €10 stay as planned.",
        ),
    )
    db = _FakeReleaseDB(
        [
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                None,
                None,
                None,
                plan_mapped,
            ),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                6,
                None,
                1,
                1,
                supp_mapped,
            ),
        ]
    )
    res = release(
        db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=corrs,
    )
    assert res.released and res.out_dir is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements

    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest_schema = json.loads(
        (REPO_ROOT / "spec" / "release" / "haushalt" / "manifest.schema.json").read_text(
            encoding="utf-8"
        )
    )
    jsonschema.Draft202012Validator(manifest_schema).validate(manifest)

    su_entries = manifest["supplement_units"]
    assert len(su_entries) == 2
    for entry in su_entries:
        assert entry["note"] == "Nur der Brandschutz wird geändert; 10 EUR bleiben wie geplant."
        assert entry["note_en"] == "Only fire protection is amended; €10 stay as planned."
        assert entry["derived_cells"]

    # Every cell in amounts.csv marked supplement_derived == 'partial_delta' is listed in manifest.json.
    csv_partial = {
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
        for r in _read_csv_dicts(res.out_dir / "amounts.csv")
        if r["supplement_derived"] == "partial_delta"
    }
    manifest_partial = {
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
        for entry in su_entries
        for c in entry["derived_cells"]
    }
    assert manifest_partial == csv_partial
    assert len(manifest_partial) > 0


def test_rv1_m1_27_row_plan_overall_and_intermediate_parent_reconcile() -> None:
    """Review 1 M1: a plan using the 27-row partial result form reconciles upper & overall sums."""
    from haushalt.structure import PlanTree, PlanUnit
    from haushalt.supplement import (
        LoadedSupplement,
        PlanCell,
        PlanLineState,
        PlanTableState,
        SupplementCell,
        SupplementLine,
        SupplementTable,
        apply_supplements,
    )

    def _p_tbl(
        tid: int, slug: str, rows: dict[int, int], labels: dict[int, str] | None = None
    ) -> PlanTableState:
        lbls = labels or {}
        return PlanTableState(
            tid,
            slug,
            "result",
            1,
            "exact",
            tuple(
                PlanLineState(
                    position=i + 1,
                    row_no=rn,
                    item_no=None,
                    breakdown=None,
                    is_total=False,
                    account_groups=(),
                    label=lbls.get(rn, f"row {rn}"),
                    page=10,
                    cells=(PlanCell(1, "plan", 2026, val, PLAN_SHA, 10),),
                )
                for i, (rn, val) in enumerate(sorted(rows.items()))
            ),
        )

    def _s_tbl(
        tid: int,
        slug: str,
        level: str,
        key: str | None,
        statement: str,
        rows: dict[int, tuple[int, int]],
        labels: dict[int, str] | None = None,
    ) -> SupplementTable:
        lbls = labels or {}
        return SupplementTable(
            tid,
            slug,
            level,
            key,
            None,
            slug,
            statement,
            1,
            "exact",
            None,
            (5,),
            tuple(
                SupplementLine(
                    position=i + 1,
                    row_no=rn,
                    item_no=None,
                    breakdown=None,
                    is_total=False,
                    account_groups=(),
                    label=lbls.get(rn, f"row {rn}"),
                    page=5,
                    cells=(
                        SupplementCell(1, "plan", 2026, prev, "previous"),
                        SupplementCell(4, "plan", 2026, new, "new"),
                    ),
                )
                for i, (rn, (prev, new)) in enumerate(sorted(rows.items()))
            ),
        )

    # 27-row partial form: 10 income, 18 global reduction, 19 expenses, 20/24/27 results.
    leaf_a = {1: 100, 10: 100, 11: 50, 18: 0, 19: 50, 20: 50, 24: 50, 27: 50}
    leaf_b = {1: 200, 10: 200, 11: 80, 18: 0, 19: 80, 20: 120, 24: 120, 27: 120}
    # Intermediate parent in 26-row form (tests cross-form leaf->parent mapping too).
    dept_26 = {1: 300, 10: 300, 11: 130, 18: 130, 19: 170, 23: 170, 26: 170}
    overall = {1: 300, 10: 300, 11: 130, 17: 130, 18: 170, 22: 170, 23: 0, 24: 170}
    ov_labels = {
        23: "Inanspruchnahme der Ausgleichsrücklage",
        24: "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage",
    }
    units = {
        "gesamt": PlanUnit("gesamt", "Gesamthaushalt", None, None, "Gesamthaushalt"),
        "dept": PlanUnit("dept", "Sachbereich", "1", None, "Dept 1", "gesamt"),
        "a": PlanUnit("a", "Produkt", "11101", "1.1.1.01", "A", "dept"),
        "b": PlanUnit("b", "Produkt", "11102", "1.1.1.02", "B", "dept"),
    }
    tree = PlanTree(
        units=units,
        parent={"gesamt": None, "dept": "gesamt", "a": "dept", "b": "dept"},
        children={"gesamt": ("dept",), "dept": ("a", "b"), "a": (), "b": ()},
        top_level=("gesamt",),
        root_slug="gesamt",
        has_figures=frozenset({"gesamt", "dept", "a", "b"}),
        leaves_by_unit={"gesamt": ("a", "b"), "dept": ("a", "b"), "a": ("a",), "b": ("b",)},
        leaves=("a", "b"),
    )
    plan_tables = [
        _p_tbl(1, "gesamt", overall, ov_labels),
        _p_tbl(2, "dept", dept_26),
        _p_tbl(3, "a", leaf_a),
        _p_tbl(4, "b", leaf_b),
    ]
    supp_a = {rn: (v, v + 10 if rn in (1, 10, 20, 24, 27) else v) for rn, v in leaf_a.items()}
    supp_ov = {
        rn: (v, v + 10 if rn in (1, 10, 18, 22) else v) for rn, v in overall.items() if rn <= 22
    }
    supp_ov[23] = (0, 0)
    supp_ov[24] = (0, 0)
    supp_ov[25] = (170, 180)
    supp_ov_labels = {
        23: "Glob. Minderaufw.",
        24: "Inanspruchnahme der Ausgleichsrücklage",
        25: "Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage",
    }
    supplement = LoadedSupplement(
        load_id=9,
        document_id=9,
        plan_year=2026,
        supplement=1,
        title="1. Nachtragshaushalt",
        official_url="https://example.invalid/n.pdf",
        sha256=SUPP1_SHA,
        pages=20,
        fetched_at=NOW,
        source_date=None,
        tables=(
            _s_tbl(11, "ov", "Gesamthaushalt", None, "result", supp_ov, supp_ov_labels),
            _s_tbl(12, "ovf", "Gesamthaushalt", None, "financial", {1: (0, 0)}),
            _s_tbl(13, "pa", "Produkt", "11101", "result", supp_a),
        ),
    )
    ev = apply_supplements(
        plan_year=2026,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes={s: u.code for s, u in units.items()},
        plan_tables=plan_tables,
        supplements=[supplement],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev.held_back == (), ev.held_back[0].reason
    assert len(ev.applied) == 1
    by_unit = {
        t.unit_slug: {ln.row_no: ln.cells[0].amount_eur for ln in t.lines}
        for t in ev.tables_in_force
    }
    assert by_unit["gesamt"][10] == 310
    assert by_unit["gesamt"][17] == 130
    assert by_unit["gesamt"][22] == 180
    assert by_unit["gesamt"][24] == 180
    assert by_unit["dept"][10] == 310
    assert by_unit["dept"][18] == 130
    assert by_unit["dept"][26] == 180


def test_rv1_l1_stale_amends_load_id_holds_back_supplement_until_reloaded(tmp_path: Path) -> None:
    """Review 1 L1: reloading the base plan makes an older supplement load stale until reloaded."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900)
    supp = _r3_base_supp()
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    # Current base plan load is id=3, but supplement load id=2 still has amends_load_id=1.
    db_stale = _FakeReleaseDB(
        [
            (3, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                supp,
            ),
        ]
    )
    res_stale = release(
        db_stale,  # type: ignore[arg-type]
        _make_instance(tmp_path / "stale"),
        released_by="Tester",
        out_dir=tmp_path / "out_stale",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_stale.released
    assert res_stale.plans[0].applied_supplements == ()
    assert len(res_stale.plans[0].held_back_supplements) == 1
    reason = res_stale.plans[0].held_back_supplements[0].reason
    assert "1" in reason and "3" in reason

    # Reloading the supplement produces load id=4 with amends_load_id=3 -> applies cleanly.
    db_fresh = _FakeReleaseDB(
        [
            (3, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                4,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                3,
                supp,
            ),
        ]
    )
    res_fresh = release(
        db_fresh,  # type: ignore[arg-type]
        _make_instance(tmp_path / "fresh"),
        released_by="Tester",
        out_dir=tmp_path / "out_fresh",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_fresh.released
    assert res_fresh.plans[0].held_back_supplements == ()
    assert len(res_fresh.plans[0].applied_supplements) == 1


def test_rv1_l2_supplement_item_previous_checked_and_new_item_added(tmp_path: Path) -> None:
    """Review 1 L2: supplement item previous is verified and new supplement items are added."""
    plan = _base_plan_reading(it_old_val=0, it_new_val=500, fire_val=900, with_detailed_items=True)
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    def _supp_with_items(it_items: list[Item]) -> MappedReading:
        res_cols = _supp_result_cols(2026)
        fin_cols = _supp_fin_cols(2026)
        it_rows = _build_supp_result_rows({1: 200, 11: 500}, {1: 250, 11: 500}, use_27=True, page=4)
        it_rows[1].items = it_items
        it_rows[1].breakdown = True
        tables = [
            Table(
                "result",
                2026,
                Unit("", None, None, ""),
                [],
                res_cols,
                _build_supp_result_rows(
                    {1: 300, 11: 1400}, {1: 350, 11: 1400}, overall=True, page=2
                ),
                pages=[2],
                supplement=1,
                overall=True,
            ),
            Table(
                "financial",
                2026,
                Unit("", None, None, ""),
                [],
                res_cols,
                _build_supp_fin_rows(
                    {1: 300, 10: 1400, 29: 1000}, {1: 300, 10: 1400, 29: 1000}, overall=True, page=3
                ),
                pages=[3],
                supplement=1,
                overall=True,
            ),
            Table(
                "result",
                2026,
                Unit("Produkt", "11160", None, "IT"),
                [],
                res_cols,
                it_rows,
                pages=[4],
                supplement=1,
            ),
            Table(
                "financial",
                2026,
                Unit("Produkt", "11160", None, "IT"),
                [],
                fin_cols,
                _build_supp_fin_rows(
                    {1: 200, 10: 500, 29: 1000},
                    {1: 200, 10: 500, 29: 1000},
                    prev_commit={29: 300},
                    new_commit={29: 300},
                    page=5,
                ),
                pages=[5],
                supplement=1,
            ),
        ]
        return map_reading(Reading(tables=tables, pages=10), profile=SCHLESWIG_HOLSTEIN)

    # Part A: item 4012000 prints wrong previous (90 != plan 80) while row 1 total still matches 200.
    bad_items = [
        Item("4012000", 1, 4, ["40"], ["Ertrag A"], {4: 90, 5: 40, 6: 0, 7: 130}),
        Item("4013000", 1, 4, ["40"], ["Ertrag B"], {4: 110, 5: 10, 6: 0, 7: 120}),
    ]
    db_bad = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                _supp_with_items(bad_items),
            ),
        ]
    )
    res_bad = release(
        db_bad,  # type: ignore[arg-type]
        _make_instance(tmp_path / "bad"),
        released_by="Tester",
        out_dir=tmp_path / "out_bad",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_bad.plans[0].applied_supplements == ()
    assert len(res_bad.plans[0].held_back_supplements) == 1
    bad_reason = res_bad.plans[0].held_back_supplements[0].reason
    assert "4012000" in bad_reason and "90" in bad_reason and "80" in bad_reason

    # Part B: existing items match previous (80, 120) and supplement adds new item 4014000 (0 -> 50).
    good_items = [
        Item("4012000", 1, 4, ["40"], ["Ertrag A"], {4: 80, 5: 0, 6: 0, 7: 80}),
        Item("4013000", 1, 4, ["40"], ["Ertrag B"], {4: 120, 5: 0, 6: 0, 7: 120}),
        Item("4014000", 1, 4, ["40"], ["Ertrag C neu"], {4: 0, 5: 50, 6: 0, 7: 50}),
    ]
    db_good = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (
                2,
                2026,
                "supplementary_budget",
                "1. Nachtrag 2026",
                SUPP1_SHA,
                10,
                None,
                1,
                1,
                _supp_with_items(good_items),
            ),
        ]
    )
    res_good = release(
        db_good,  # type: ignore[arg-type]
        _make_instance(tmp_path / "good"),
        released_by="Tester",
        out_dir=tmp_path / "out_good",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_good.released and res_good.out_dir is not None
    assert res_good.plans[0].applied_supplements, res_good.plans[0].held_back_supplements
    it_items_in_force = {
        r["item_no"]: r
        for r in _read_csv_dicts(res_good.out_dir / "amounts.csv")
        if r["unit_slug"] == "produktbudget-530101"
        and r["statement"] == "result"
        and int(r["row_no"]) == 1
        and r["item_no"] != ""
        and r["kind"] == "plan"
        and r["fiscal_year"] == "2026"
    }
    assert set(it_items_in_force) == {"4012000", "4013000", "4014000"}
    assert sum(int(r["amount_eur"]) for r in it_items_in_force.values()) == 250
    assert it_items_in_force["4014000"]["amount_eur"] == "50"
    assert it_items_in_force["4014000"]["supplement"] == "1"
    assert it_items_in_force["4014000"]["replaced_amount_eur"] == ""


def test_r4_f1_items_below_unchanged_reprinted_row_stay_in_force(tmp_path: Path) -> None:
    """Passing-review F1: items below a row reprinted unchanged stay in force with no replaced entry."""
    from haushalt.answers import get_unit

    plan = _base_plan_reading(with_detailed_items=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Row 1 (income 200 = items 80 + 120) is reprinted unchanged; only row 11 changes (500 -> 560).
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1460}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000},
                        {1: 300, 10: 1460, 29: 1000},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 200, 11: 560}, page=4),
                    pages=[4],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 200, 10: 560, 29: 1000},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=5,
                    ),
                    pages=[5],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(
            Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="x"),
        ),
    )
    assert res.released and res.label is not None and res.out_dir is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements

    amounts = _read_csv_dicts(res.out_dir / "amounts.csv")
    items_2026 = {
        r["item_no"]: r
        for r in amounts
        if r["unit_slug"] == "produktbudget-530101" and r["item_no"] and r["fiscal_year"] == "2026"
    }
    assert len(items_2026) == 2
    assert items_2026["4012000"]["amount_eur"] == "80"
    assert items_2026["4013000"]["amount_eur"] == "120"
    assert items_2026["4012000"]["supplement"] == ""
    assert items_2026["4013000"]["supplement"] == ""

    manifest = json.loads((res.out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["supplements"][0]["dropped_items"] == 0
    assert fake_db._published_dropped_items == []

    # In getUnit, both items keep their 2026 amounts with no replaced entry.
    unit = get_unit(
        _published_release_from_fake_db(fake_db, res.label),
        ARS,
        2026,
        "produktbudget-530101",
    )
    det_res = next(t for t in unit["tables"] if t["statement"] == "result" and t["detailed"])
    col_2026 = next(
        i
        for i, col in enumerate(det_res["columns"])
        if col["fiscal_year"] == 2026 and col["role"] == "plan"
    )
    for item_no, expected_amt in (("4012000", 80), ("4013000", 120)):
        ln = next(line for line in det_res["lines"] if line["item"] == item_no)
        assert ln["amounts"][col_2026] == expected_amt
        assert "replaced" not in ln or ln["replaced"][col_2026] is None


def _build_multipage_fin_rows(
    prev_plan: dict[int, int],
    new_plan: dict[int, int],
    *,
    page_first: int,
    page_second: int,
    split_row: int = 36,
) -> dict[int, Row]:
    """Build an overall financial supplement table spanning two pages."""
    rows = _build_supp_fin_rows(prev_plan, new_plan, overall=True, page=page_first)
    return {
        rn: Row(
            number=r.number,
            page=page_first if rn < split_row else page_second,
            groups=r.groups,
            words=r.words,
            amounts=r.amounts,
        )
        for rn, r in rows.items()
    }


def _build_multipage_plan_fin_rows(
    cols: Sequence[Column],
    overrides: dict[int, dict[int, int]],
    *,
    page_first: int,
    page_second: int,
    split_row: int = 36,
) -> dict[int, Row]:
    """Build an original overall financial plan table spanning two pages."""
    rows = _build_plan_rows("financial", cols, overrides, overall=True, page=page_first)
    return {
        rn: Row(
            number=r.number,
            page=page_first if rn < split_row else page_second,
            groups=r.groups,
            words=r.words,
            amounts=r.amounts,
        )
        for rn, r in rows.items()
    }


def test_whole_budget_totals_cite_overall_pages_and_clear_derived(tmp_path: Path) -> None:
    """Reqs 1–5: whole-budget totals equal to printed overall plans clear derived and cite pages.

    Also verifies:
    - original financial plan absent -> financial ``page`` stays ``None``;
    - intermediate upper units and the partial fire unit keep ``derived: True``;
    - ``amounts.csv`` / ``units.csv`` gain no duplicate overall financial rows;
    - an unsupplemented plan year (2025) stays byte-for-byte identical.
    """
    from haushalt.freeze import freeze_release

    plan_2025_cols_res = _plan_cols("result", 2025)
    plan_2025_cols_fin = _plan_cols("financial", 2025)
    sb_25 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u_25 = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    r25 = _build_plan_rows("result", plan_2025_cols_res, {1: {5: 100, 6: 120, 7: 120}}, page=11)
    f25 = _build_plan_rows("financial", plan_2025_cols_fin, {1: {5: 100, 6: 120, 8: 120}}, page=12)
    ov25 = _build_plan_rows(
        "result", plan_2025_cols_res, {1: {5: 100, 6: 120, 7: 120}}, overall=True, page=4
    )
    plan_2025 = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2025,
                    Unit("", None, None, ""),
                    [],
                    plan_2025_cols_res,
                    ov25,
                    pages=[4],
                    overall=True,
                ),
                Table("result", 2025, sb_25, [], plan_2025_cols_res, r25, pages=[10]),
                Table("result", 2025, u_25, [sb_25], plan_2025_cols_res, r25, pages=[11]),
                Table("financial", 2025, u_25, [sb_25], plan_2025_cols_fin, f25, pages=[12]),
            ],
            pages=20,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    plan_2026 = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    # Supplement 1 updates both a normal unit (530101) and the partial fire unit (810101,
    # partial = true, unamended_rows={11: 100} / {10: 100}) so financial leaves carry derived=True.
    # Overall result stands on p. 26; overall financial spans pp. 29-30 (rows 1..35 on p. 29,
    # rows 36..43 on p. 30).
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 350, 11: 1520}, overall=True, page=26
                    ),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_multipage_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 350, 10: 1520, 29: 700, 37: 3000, 40: 350},
                        page_first=29,
                        page_second=30,
                    ),
                    pages=[29, 30],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 250, 11: 560}, page=40),
                    pages=[40],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 250, 10: 560, 29: 700},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=41,
                    ),
                    pages=[41],
                    supplement=1,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 100, 11: 800}, {1: 100, 11: 860}, page=45),
                    pages=[45],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 100, 10: 800, 37: 5000, 40: 400},
                        {1: 100, 10: 860, 37: 3000, 40: 350},
                        include_financing=True,
                        page=46,
                    ),
                    pages=[46],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    plan_2025_sha = "5" * 64
    base_corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="x"),
    )
    supp_corrs: tuple[Correction, ...] = (
        *base_corrs,
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            statement="result",
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            partial=True,
            unamended_rows=((11, 100),),
            reason="partial fire unit",
            note="Brandschutz Teil",
            note_en="Fire brigade partial",
        ),
        SupplementUnit(
            plan_year=2026,
            supplement=1,
            statement="financial",
            supplement_key="12600",
            plan_slug="produktbudget-810101",
            partial=True,
            unamended_rows=((10, 100),),
            reason="partial fire unit",
            note="Brandschutz Teil",
            note_en="Fire brigade partial",
        ),
    )

    # Baseline without supplement (for 2025 byte-identity).
    db_base = _FakeReleaseDB(
        [
            (
                10,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                plan_2025_sha,
                20,
                None,
                None,
                None,
                plan_2025,
            ),
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                None,
                None,
                None,
                plan_2026,
            ),
        ]
    )
    res_base = release(
        db_base,  # type: ignore[arg-type]
        _make_instance(tmp_path / "inst_base"),
        released_by="Tester",
        out_dir=tmp_path / "out_base",
        released_at=NOW,
        corrections=base_corrs,
    )
    assert res_base.released and res_base.label is not None
    freeze_base = tmp_path / "freeze_base"
    freeze_release(_published_release_from_fake_db(db_base, res_base.label), freeze_base)

    # Release WITH Supplement 1.
    db_supp = _FakeReleaseDB(
        [
            (
                10,
                2025,
                "budget_plan",
                "Haushaltsplan 2025",
                plan_2025_sha,
                20,
                None,
                None,
                None,
                plan_2025,
            ),
            (
                1,
                2026,
                "budget_plan",
                "Haushaltsplan 2026",
                PLAN_SHA,
                30,
                None,
                None,
                None,
                plan_2026,
            ),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res_supp = release(
        db_supp,  # type: ignore[arg-type]
        _make_instance(tmp_path / "inst_supp"),
        released_by="Tester",
        out_dir=tmp_path / "out_supp",
        released_at=NOW,
        corrections=supp_corrs,
    )
    assert res_supp.released and res_supp.label is not None and res_supp.out_dir is not None
    p2026 = next(p for p in res_supp.plans if p.plan_year == 2026)
    assert p2026.applied_supplements, p2026.held_back_supplements

    # Requirement 4: amounts.csv gains no duplicate overall financial rows for 2026.
    csv_rows = _read_csv_dicts(res_supp.out_dir / "amounts.csv")
    ov_fin_csv = [
        r
        for r in csv_rows
        if r["plan_year"] == "2026"
        and r["unit_slug"] == "gesamthaushalt"
        and r["statement"] == "financial"
    ]
    assert ov_fin_csv == []

    freeze_supp = tmp_path / "freeze_supp"
    freeze_release(_published_release_from_fake_db(db_supp, res_supp.label), freeze_supp)

    # 1. Plan.totals, PlanSummary.totals, Budget.years[2026].{best,planned}.totals
    plan_json = json.loads(
        (freeze_supp / "v1" / "budget" / ARS / "plans" / "2026.json").read_text(encoding="utf-8")
    )
    budget_json = json.loads(
        (freeze_supp / "v1" / "budget" / f"{ARS}.json").read_text(encoding="utf-8")
    )
    plan_tot_2026 = next(
        t for t in plan_json["totals"] if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    summary_2026 = next(p for p in budget_json["plans"] if p["plan_year"] == 2026)
    summary_tot_2026 = next(
        t for t in summary_2026["totals"] if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    year_2026 = next(y for y in budget_json["years"] if y["fiscal_year"] == 2026)
    for target in (
        plan_tot_2026,
        summary_tot_2026,
        year_2026["best"]["totals"],
        year_2026["planned"]["totals"],
    ):
        assert (target["income"], target["expenses"], target["result"]) == (350, 1520, -1170)
        rep = target["replaced"]
        assert rep["supplement_page"] == 26
        assert rep["page"] == 5
        assert "derived" not in rep

    # 2. Both lenses: root figures (p. 26 / orig p. 5) and root financial (first changed p. 29 / orig None)
    for lens in ("task", "department"):
        lens_json = json.loads(
            (
                freeze_supp / "v1" / "budget" / ARS / "plans" / "2026" / "lenses" / f"{lens}.json"
            ).read_text(encoding="utf-8")
        )
        root = lens_json["nodes"][0]
        r_res = next(f for f in root["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan")
        assert r_res["replaced"]["supplement_page"] == 26
        assert r_res["replaced"]["page"] == 5
        assert "derived" not in r_res["replaced"]

        r_fin = next(
            f for f in root["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert r_fin["investing_out"] == 700
        assert r_fin["borrowing"] == 3000
        assert r_fin["repayment"] == 350
        assert r_fin["replaced"]["supplement_page"] == 29
        assert r_fin["replaced"]["page"] is None
        assert "derived" not in r_fin["replaced"]

        # Requirement 10: root kinds & financial_kinds verify each row against the printed
        # overall plan (including row 11 staff costs and financial rows 10/37/40 that include
        # the partial fire unit 810101).
        r_res_idx = next(
            i
            for i, f in enumerate(root["figures"])
            if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        for row_no, expected_cur, expected_orig in ((1, 350, 300), (11, 1520, 1400)):
            kind_entry = next(k for k in root["kinds"] if k["row"] == row_no)
            assert kind_entry["amounts"][r_res_idx] == expected_cur
            k_rep = kind_entry["replaced"][r_res_idx]
            assert k_rep["amount_eur"] == expected_orig
            assert k_rep["supplement_page"] == 26
            assert k_rep["page"] == 5
            assert "derived" not in k_rep

        r_fin_idx = next(
            i
            for i, f in enumerate(root["financial"])
            if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        for row_no, expected_cur, expected_orig, expected_sp in (
            (1, 350, 300, 29),
            (10, 1520, 1400, 29),
            (29, 700, 1000, 29),
            (37, 3000, 5000, 30),
            (40, 350, 400, 30),
        ):
            fk_entry = next(k for k in root["financial_kinds"] if k["row"] == row_no)
            assert fk_entry["amounts"][r_fin_idx] == expected_cur
            fk_rep = fk_entry["replaced"][r_fin_idx]
            assert fk_rep["amount_eur"] == expected_orig
            assert fk_rep["supplement_page"] == expected_sp
            assert fk_rep["page"] is None
            assert "derived" not in fk_rep

        # Requirement 5 & Review 2 M1: partial fire unit keeps derived=True and
        # supplement_page=None in both lenses (matching the OpenAPI contract).
        fire_node = next(n for n in lens_json["nodes"] if n["id"] == "produktbudget-810101")
        fire_res = next(
            f for f in fire_node["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        fire_fin = next(
            f for f in fire_node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fire_res["replaced"]["derived"] is True
        assert fire_res["replaced"]["supplement_page"] is None
        assert fire_fin["replaced"]["derived"] is True
        assert fire_fin["replaced"]["supplement_page"] is None

        for node in lens_json["nodes"]:
            for stmt_key in ("figures", "financial"):
                for fig in node.get(stmt_key, ()):
                    rep = fig.get("replaced")
                    if rep and rep.get("derived") is True:
                        assert rep["supplement_page"] is None, (
                            f"{lens}/{node['id']}/{stmt_key} derived figure cited supplement_page"
                        )

    # Requirement 5: Sachbereich intermediate unit keeps derived=True and supplement_page=None.
    dept_json = json.loads(
        (
            freeze_supp / "v1" / "budget" / ARS / "plans" / "2026" / "lenses" / "department.json"
        ).read_text(encoding="utf-8")
    )
    sb_node = next(n for n in dept_json["nodes"] if n["id"] == "sachbereich-1")
    sb_res = next(f for f in sb_node["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan")
    assert sb_res["replaced"]["derived"] is True
    assert sb_res["replaced"]["supplement_page"] is None

    # Requirement 5 (corrected) & Requirement 10: gesamthaushalt unit node IS the whole budget,
    # so its financial totals, kinds, and financial_kinds all clear derived and cite overall pages.
    gh_node = next(n for n in dept_json["nodes"] if n["id"] == "gesamthaushalt")
    gh_fin = next(
        f for f in gh_node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert gh_fin["investing_out"] == 700
    assert gh_fin["borrowing"] == 3000
    assert gh_fin["repayment"] == 350
    assert gh_fin["replaced"]["supplement_page"] == 29
    assert gh_fin["replaced"]["page"] is None
    assert "derived" not in gh_fin["replaced"]

    gh_res_idx = next(
        i
        for i, f in enumerate(gh_node["figures"])
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    gh_k11 = next(k for k in gh_node["kinds"] if k["row"] == 11)
    assert gh_k11["amounts"][gh_res_idx] == 1520
    assert gh_k11["replaced"][gh_res_idx]["supplement_page"] == 26
    assert gh_k11["replaced"][gh_res_idx]["page"] == 5
    assert "derived" not in gh_k11["replaced"][gh_res_idx]

    gh_fin_idx = next(
        i
        for i, f in enumerate(gh_node["financial"])
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    gh_fk37 = next(k for k in gh_node["financial_kinds"] if k["row"] == 37)
    assert gh_fk37["amounts"][gh_fin_idx] == 3000
    assert gh_fk37["replaced"][gh_fin_idx]["supplement_page"] == 30
    assert gh_fk37["replaced"][gh_fin_idx]["page"] is None
    assert "derived" not in gh_fk37["replaced"][gh_fin_idx]

    # Requirement 5: Plan 2025 frozen answers stay byte-for-byte identical.
    assert (freeze_supp / "v1" / "budget" / ARS / "plans" / "2025.json").read_bytes() == (
        freeze_base / "v1" / "budget" / ARS / "plans" / "2025.json"
    ).read_bytes()
    dir_25_base = freeze_base / "v1" / "budget" / ARS / "plans" / "2025"
    dir_25_supp = freeze_supp / "v1" / "budget" / ARS / "plans" / "2025"
    files_25 = sorted(p.relative_to(dir_25_base) for p in dir_25_base.rglob("*.json"))
    assert files_25 == sorted(p.relative_to(dir_25_supp) for p in dir_25_supp.rglob("*.json"))
    for rel_path in files_25:
        assert (dir_25_supp / rel_path).read_bytes() == (dir_25_base / rel_path).read_bytes()


def test_whole_budget_totals_multi_page_first_changed_page_and_original_financial_page(
    tmp_path: Path,
) -> None:
    """Reqs 2 & 3: multi-page changed figures cite the first changed page on both original and supplement."""
    from haushalt.answers import get_lens

    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u1 = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    u2 = Unit("Produktbudget", "810101", "1.2.6.00", "Brandschutz")

    u1_res = _build_plan_rows("result", res_cols, {1: {5: 100, 6: 200, 7: 200}}, page=12)
    u2_res = _build_plan_rows("result", res_cols, {1: {5: 50, 6: 100, 7: 100}}, page=13)
    tot_r1 = {c.number: u1_res[1].amounts[c.number] + u2_res[1].amounts[c.number] for c in res_cols}
    sb1_res = _build_plan_rows("result", res_cols, {1: tot_r1}, page=10)
    ov_res = _build_plan_rows("result", res_cols, {1: tot_r1}, overall=True, page=98)

    u1_fin = _build_plan_rows(
        "financial", fin_cols, {1: {5: 100, 6: 200, 8: 200}}, include_financing=True, page=22
    )
    u2_fin = _build_plan_rows(
        "financial",
        fin_cols,
        {1: {5: 50, 6: 100, 8: 100}, 37: {5: 0, 6: 5000, 8: 0}},
        include_financing=True,
        page=23,
    )
    # Original overall financial plan spans pp. 100-101 (rows 1..35 on p. 100, rows 36..43 on p. 101).
    ov_fin = _build_multipage_plan_fin_rows(
        fin_cols,
        {1: {5: 150, 6: 300, 8: 300}, 37: {5: 0, 6: 5000, 8: 0}},
        page_first=100,
        page_second=101,
    )

    plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    ov_res,
                    pages=[98],
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    fin_cols,
                    ov_fin,
                    pages=[100, 101],
                    overall=True,
                ),
                Table("result", 2026, sb1, [], res_cols, sb1_res, pages=[10]),
                Table("result", 2026, u1, [sb1], res_cols, u1_res, pages=[12]),
                Table("result", 2026, u2, [sb1], res_cols, u2_res, pages=[13]),
                Table("financial", 2026, u1, [sb1], fin_cols, u1_fin, pages=[22]),
                Table("financial", 2026, u2, [sb1], fin_cols, u2_fin, pages=[23]),
            ],
            pages=120,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Supplement changes ONLY row 37 (borrowing: 5000 -> 3000), which stands on the SECOND page
    # of both the original overall financial plan (p. 101) and the supplement's overall financial
    # plan (p. 30).
    s_res_cols = _supp_result_cols(2026)
    s_fin_cols = _supp_fin_cols(2026)
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 300}, {1: 300}, overall=True, page=26),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_multipage_fin_rows(
                        {1: 300, 37: 5000},
                        {1: 300, 37: 3000},
                        page_first=29,
                        page_second=30,
                    ),
                    pages=[29, 30],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    s_fin_cols,
                    _build_supp_fin_rows(
                        {1: 100, 37: 5000},
                        {1: 100, 37: 3000},
                        include_financing=True,
                        page=46,
                    ),
                    pages=[46],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 120, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
    )
    assert res.released and res.label is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements

    pub = _published_release_from_fake_db(fake_db, res.label)
    for lens in ("task", "department"):
        nodes = get_lens(pub, ARS, 2026, lens)["nodes"]
        root = nodes[0]
        fin_2026 = next(
            f for f in root["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fin_2026["borrowing"] == 3000
        assert fin_2026["replaced"]["borrowing"] == 5000
        assert fin_2026["replaced"]["supplement_page"] == 30
        assert fin_2026["replaced"]["page"] == 101
        assert "derived" not in fin_2026["replaced"]

        # Requirement 10 + 3: financial_kinds row 37 cites supplement p. 30 and original p. 101.
        fin_idx = next(
            i
            for i, f in enumerate(root["financial"])
            if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        fk37 = next(k for k in root["financial_kinds"] if k["row"] == 37)
        assert fk37["replaced"][fin_idx]["supplement_page"] == 30
        assert fk37["replaced"][fin_idx]["page"] == 101
        assert "derived" not in fk37["replaced"][fin_idx]

        if lens == "department":
            gh = next(n for n in nodes if n["id"] == "gesamthaushalt")
            gh_idx = next(
                i
                for i, f in enumerate(gh["financial"])
                if f["fiscal_year"] == 2026 and f["role"] == "plan"
            )
            gh_fk37 = next(k for k in gh["financial_kinds"] if k["row"] == 37)
            assert gh_fk37["replaced"][gh_idx]["supplement_page"] == 30
            assert gh_fk37["replaced"][gh_idx]["page"] == 101
            assert "derived" not in gh_fk37["replaced"][gh_idx]


def test_whole_budget_totals_stay_derived_when_overall_row_missing_or_differs(
    tmp_path: Path,
) -> None:
    """Req 1 & 3: numeric equality is checked field by field; any missing or differing row falls back."""
    from dataclasses import replace

    from haushalt.answers import get_lens, get_plan

    plan = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 350, 11: 1460}, overall=True, page=26
                    ),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_multipage_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 350, 10: 1460, 29: 700, 37: 5000, 40: 400},
                        page_first=29,
                        page_second=30,
                    ),
                    pages=[29, 30],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 250, 11: 560}, page=40),
                    pages=[40],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 250, 10: 560, 29: 700},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=41,
                    ),
                    pages=[41],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(
            Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="x"),
        ),
    )
    assert res.released and res.label is not None
    pub = _published_release_from_fake_db(fake_db, res.label)

    # Positive control: unmutated release matches overall printed rows.
    tot_ok = next(
        t
        for t in get_plan(pub, ARS, 2026)["totals"]
        if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    assert tot_ok["replaced"]["supplement_page"] == 26
    assert tot_ok["replaced"]["page"] == 5
    assert "derived" not in tot_ok["replaced"]

    root_fin_ok = next(
        f
        for f in get_lens(pub, ARS, 2026, "task")["nodes"][0]["financial"]
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert root_fin_ok["replaced"]["supplement_page"] == 29
    assert "derived" not in root_fin_ok["replaced"]

    # Case A: one changed row in supplement's overall result differs by 1 EUR -> derived=True, supplement_page=None.
    supp_overall = getattr(pub, "supplement_overall", ())
    mutated_supp_res = tuple(
        replace(r, amount_eur=r.amount_eur + 1) if r.statement == "result" and r.row_no == 17 else r
        for r in supp_overall
    )
    mutated_amounts_res = tuple(
        replace(a, amount_eur=a.amount_eur + 1)
        if a.unit_slug == "gesamthaushalt" and a.statement == "result" and a.row_no == 17
        else a
        for a in pub.amounts
    )
    pub_diff_res = replace(
        pub,
        amounts=mutated_amounts_res,
        **({"supplement_overall": mutated_supp_res} if hasattr(pub, "supplement_overall") else {}),
    )
    tot_diff = next(
        t
        for t in get_plan(pub_diff_res, ARS, 2026)["totals"]
        if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    assert tot_diff["replaced"]["derived"] is True
    assert tot_diff["replaced"]["supplement_page"] is None
    assert tot_diff["replaced"]["page"] == 5

    # Case B: one changed row missing from supplement's overall financial plan -> derived=True, supplement_page=None.
    pub_missing_fin = replace(
        pub,
        **(
            {
                "supplement_overall": tuple(
                    r for r in supp_overall if not (r.statement == "financial" and r.row_no == 34)
                )
            }
            if hasattr(pub, "supplement_overall")
            else {}
        ),
    )
    root_fin_missing = next(
        f
        for f in get_lens(pub_missing_fin, ARS, 2026, "task")["nodes"][0]["financial"]
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert root_fin_missing["replaced"]["derived"] is True
    assert root_fin_missing["replaced"]["supplement_page"] is None

    # Case C: original plan's overall result differs on one changed row -> page=None, supplement_page stays 26.
    mutated_orig_amounts = tuple(
        replace(a, replaced_amount_eur=a.replaced_amount_eur + 1)
        if (
            a.unit_slug == "gesamthaushalt"
            and a.statement == "result"
            and a.row_no == 10
            and a.replaced_amount_eur is not None
        )
        else a
        for a in pub.amounts
    )
    pub_orig_diff = replace(pub, amounts=mutated_orig_amounts)
    tot_orig_diff = next(
        t
        for t in get_plan(pub_orig_diff, ARS, 2026)["totals"]
        if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    assert tot_orig_diff["replaced"]["page"] is None
    assert tot_orig_diff["replaced"]["supplement_page"] == 26
    assert "derived" not in tot_orig_diff["replaced"]


def test_whole_budget_totals_stay_derived_when_supplement_overall_table_is_empty(
    tmp_path: Path,
) -> None:
    """L3: published.haushalt_supplement_overall is the sole source of supplement overall rows.

    Re-freezing a release whose ``supplement_overall`` table is empty (e.g. published before
    migration 0012) must leave both result and financial whole-budget totals ``derived: True``
    with ``supplement_page: None``, even when ``amounts`` holds ``gesamthaushalt`` result rows.
    """
    from dataclasses import replace

    from haushalt.answers import get_lens, get_plan

    plan = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 350, 11: 1460}, overall=True, page=26
                    ),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_multipage_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 40: 400},
                        {1: 350, 10: 1460, 29: 700, 37: 5000, 40: 400},
                        page_first=29,
                        page_second=30,
                    ),
                    pages=[29, 30],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    res_cols,
                    _build_supp_result_rows({1: 200, 11: 500}, {1: 250, 11: 560}, page=40),
                    pages=[40],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    fin_cols,
                    _build_supp_fin_rows(
                        {1: 200, 10: 500, 29: 1000},
                        {1: 250, 10: 560, 29: 700},
                        prev_commit={29: 300},
                        new_commit={29: 300},
                        page=41,
                    ),
                    pages=[41],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(
            Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="x"),
        ),
    )
    assert res.released and res.label is not None
    pub = _published_release_from_fake_db(fake_db, res.label)
    # Confirm amounts still hold gesamthaushalt result rows with supplement=1, page=26.
    assert any(
        a.unit_slug == "gesamthaushalt"
        and a.statement == "result"
        and a.supplement == 1
        and a.page == 26
        for a in pub.amounts
    )

    pub_pre_0012 = replace(pub, supplement_overall=())
    plan_tot = next(
        t
        for t in get_plan(pub_pre_0012, ARS, 2026)["totals"]
        if t["fiscal_year"] == 2026 and t["role"] == "plan"
    )
    assert plan_tot["replaced"]["derived"] is True
    assert plan_tot["replaced"]["supplement_page"] is None
    assert plan_tot["replaced"]["page"] == 5

    for lens in ("task", "department"):
        root = get_lens(pub_pre_0012, ARS, 2026, lens)["nodes"][0]
        r_res = next(f for f in root["figures"] if f["fiscal_year"] == 2026 and f["role"] == "plan")
        assert r_res["replaced"]["derived"] is True
        assert r_res["replaced"]["supplement_page"] is None
        assert r_res["replaced"]["page"] == 5

        r_fin = next(
            f for f in root["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert r_fin["replaced"]["derived"] is True
        assert r_fin["replaced"]["supplement_page"] is None
        assert r_fin["replaced"]["page"] is None


def test_unit_statement_figures_cite_first_changed_page_or_null_when_missing(
    tmp_path: Path,
) -> None:
    """L2: non-root unit tables spanning pages cite the first changed page, or null if any lacks one."""
    from dataclasses import replace

    from haushalt.answers import get_lens

    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u1 = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")

    u1_res = _build_plan_rows("result", res_cols, {1: {5: 100, 6: 200, 7: 200}}, page=12)
    sb1_res = _build_plan_rows("result", res_cols, {1: {5: 100, 6: 200, 7: 200}}, page=10)
    ov_res = _build_plan_rows(
        "result", res_cols, {1: {5: 100, 6: 200, 7: 200}}, overall=True, page=5
    )

    # Non-root unit financial table spans two pages in the original plan (pp. 22-23)
    # and two pages in the supplement (pp. 41-42), with changed rows on both pages.
    u1_fin_raw = _build_plan_rows(
        "financial",
        fin_cols,
        {1: {5: 100, 6: 200, 8: 200}, 29: {5: 0, 6: 1000, 8: 0}, 37: {5: 0, 6: 5000, 8: 0}},
        include_financing=True,
        page=22,
    )
    u1_fin = {
        rn: Row(
            number=r.number,
            page=22 if rn < 36 else 23,
            groups=r.groups,
            words=r.words,
            amounts=r.amounts,
        )
        for rn, r in u1_fin_raw.items()
    }

    plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    ov_res,
                    pages=[5],
                    overall=True,
                ),
                Table("result", 2026, sb1, [], res_cols, sb1_res, pages=[10]),
                Table("result", 2026, u1, [sb1], res_cols, u1_res, pages=[12]),
                Table("financial", 2026, u1, [sb1], fin_cols, u1_fin, pages=[22, 23]),
            ],
            pages=30,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    s_res_cols = _supp_result_cols(2026)
    s_fin_cols = _supp_fin_cols(2026)
    u1_supp_fin_raw = _build_supp_fin_rows(
        {1: 200, 29: 1000, 37: 5000},
        {1: 200, 29: 700, 37: 3000},
        include_financing=True,
        page=41,
    )
    u1_supp_fin = {
        rn: Row(
            number=r.number,
            page=41 if rn < 36 else 42,
            groups=r.groups,
            words=r.words,
            amounts=r.amounts,
        )
        for rn, r in u1_supp_fin_raw.items()
    }
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows({1: 200}, {1: 200}, overall=True, page=26),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_multipage_fin_rows(
                        {1: 200, 29: 1000, 37: 5000},
                        {1: 200, 29: 700, 37: 3000},
                        page_first=29,
                        page_second=30,
                    ),
                    pages=[29, 30],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    s_fin_cols,
                    u1_supp_fin,
                    pages=[41, 42],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
    )
    assert res.released and res.label is not None
    pub = _published_release_from_fake_db(fake_db, res.label)

    # Multi-page changed rows on non-root unit cite the first changed page on both documents.
    for lens in ("task", "department"):
        node = next(
            n for n in get_lens(pub, ARS, 2026, lens)["nodes"] if n["id"] == "produktbudget-530101"
        )
        fin_2026 = next(
            f for f in node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert fin_2026["investing_out"] == 700
        assert fin_2026["borrowing"] == 3000
        assert fin_2026["replaced"]["page"] == 22
        assert fin_2026["replaced"]["supplement_page"] == 41
        assert "derived" not in fin_2026["replaced"]

    # Missing supplement page on one changed row -> supplement_page is None; page stays 22.
    pub_missing_supp_page = replace(
        pub,
        amounts=tuple(
            replace(a, page=None)
            if (
                a.unit_slug == "produktbudget-530101"
                and a.statement == "financial"
                and a.row_no == 37
                and a.supplement == 1
            )
            else a
            for a in pub.amounts
        ),
    )
    node_no_supp = next(
        n
        for n in get_lens(pub_missing_supp_page, ARS, 2026, "task")["nodes"]
        if n["id"] == "produktbudget-530101"
    )
    fin_no_supp = next(
        f for f in node_no_supp["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert fin_no_supp["replaced"]["supplement_page"] is None
    assert fin_no_supp["replaced"]["page"] == 22

    # Missing original page on one changed row -> page is None; supplement_page stays 41.
    pub_missing_orig_page = replace(
        pub,
        amounts=tuple(
            replace(a, replaced_page=None)
            if (
                a.unit_slug == "produktbudget-530101"
                and a.statement == "financial"
                and a.row_no == 37
                and a.supplement == 1
            )
            else a
            for a in pub.amounts
        ),
    )
    node_no_orig = next(
        n
        for n in get_lens(pub_missing_orig_page, ARS, 2026, "task")["nodes"]
        if n["id"] == "produktbudget-530101"
    )
    fin_no_orig = next(
        f for f in node_no_orig["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    assert fin_no_orig["replaced"]["page"] is None
    assert fin_no_orig["replaced"]["supplement_page"] == 41

    # Review 2 M1: partial_delta changed rows spanning two supplement pages (pp. 41-42) must keep
    # derived=True and supplement_page=None (on both the unit and its single-child task group),
    # while original page still cites the first original page (22).
    pub_partial_delta = replace(
        pub,
        amounts=tuple(
            replace(a, supplement_derived="partial_delta")
            if (
                a.unit_slug == "produktbudget-530101"
                and a.statement == "financial"
                and a.supplement == 1
            )
            else a
            for a in pub.amounts
        ),
    )
    task_nodes = get_lens(pub_partial_delta, ARS, 2026, "task")["nodes"]
    for target_id in ("produktbudget-530101", "group-1-1-1"):
        target_node = next(n for n in task_nodes if n["id"] == target_id)
        target_fin = next(
            f for f in target_node["financial"] if f["fiscal_year"] == 2026 and f["role"] == "plan"
        )
        assert target_fin["replaced"]["derived"] is True
        assert target_fin["replaced"]["supplement_page"] is None
        assert target_fin["replaced"]["page"] == 22


def test_whole_budget_kinds_row_shift_and_per_row_mismatch_fallback(tmp_path: Path) -> None:
    """Req 10: whole-budget kinds map partial rows 20/21 -> overall 19/20 and fall back per row.

    Verifies:
    - partial result kind rows 20 (Finanzerträge) and 21 (Finanzaufwendungen) verify against
      overall result rows 19 and 20 respectively;
    - a kind whose printed overall row differs or is absent (or internal-transfer row 24/25)
      stays as today, while sibling kinds that still match keep derived cleared and pages set;
    - a kind whose original overall row differs gets page=None while keeping supplement_page.
    """
    from dataclasses import replace

    from haushalt.answers import get_lens

    res_cols = _plan_cols("result", 2026)
    fin_cols = _plan_cols("financial", 2026)
    sb1 = Unit("Sachbereich", "1", None, "Zentrale Verwaltung")
    u1 = Unit("Produktbudget", "530101", "1.1.1.60", "Informationstechnik")
    u2 = Unit("Produktbudget", "810101", "1.2.6.00", "Brandschutz")

    # Partial result rows include row 11, row 20 (Finanzerträge), row 21 (Finanzaufwendungen),
    # and row 24 (internal transfers, no row in overall result plan).
    u1_res = _build_plan_rows(
        "result",
        res_cols,
        {
            1: {5: 100, 6: 200, 7: 200},
            11: {5: 400, 6: 500, 7: 500},
            20: {5: 10, 6: 20, 7: 20},
            21: {5: 50, 6: 60, 7: 60},
            24: {5: 0, 6: 100, 7: 100},
            25: {5: 0, 6: 100, 7: 100},
        },
        page=12,
    )
    u2_res = _build_plan_rows(
        "result",
        res_cols,
        {
            1: {5: 50, 6: 100, 7: 100},
            11: {5: 800, 6: 900, 7: 900},
            20: {5: 5, 6: 10, 7: 10},
            21: {5: 20, 6: 30, 7: 30},
        },
        page=13,
    )
    sb1_res = _build_plan_rows(
        "result",
        res_cols,
        {
            1: {5: 150, 6: 300, 7: 300},
            11: {5: 1200, 6: 1400, 7: 1400},
            20: {5: 15, 6: 30, 7: 30},
            21: {5: 70, 6: 90, 7: 90},
            24: {5: 0, 6: 100, 7: 100},
            25: {5: 0, 6: 100, 7: 100},
        },
        page=10,
    )
    # Overall result uses Muster 1 row numbers: 19 = Finanzerträge, 20 = Finanzaufwendungen.
    ov_res = _build_plan_rows(
        "result",
        res_cols,
        {
            1: {5: 150, 6: 300, 7: 300},
            11: {5: 1200, 6: 1400, 7: 1400},
            19: {5: 15, 6: 30, 7: 30},
            20: {5: 70, 6: 90, 7: 90},
        },
        overall=True,
        page=98,
    )
    u1_fin = _build_plan_rows("financial", fin_cols, {1: {5: 100, 6: 200, 8: 200}}, page=22)
    u2_fin = _build_plan_rows("financial", fin_cols, {1: {5: 50, 6: 100, 8: 100}}, page=23)

    plan = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    ov_res,
                    pages=[98],
                    overall=True,
                ),
                Table("result", 2026, sb1, [], res_cols, sb1_res, pages=[10]),
                Table("result", 2026, u1, [sb1], res_cols, u1_res, pages=[12]),
                Table("result", 2026, u2, [sb1], res_cols, u2_res, pages=[13]),
                Table("financial", 2026, u1, [sb1], fin_cols, u1_fin, pages=[22]),
                Table("financial", 2026, u2, [sb1], fin_cols, u2_fin, pages=[23]),
            ],
            pages=120,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    s_res_cols = _supp_result_cols(2026)
    s_fin_cols = _supp_fin_cols(2026)
    # Supplement updates u1 (rows 11, 20, 21, 24) and partial u2 (row 11: unamended 100, delta +60).
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400, 19: 30, 20: 90},
                        {1: 300, 11: 1520, 19: 45, 20: 75},
                        overall=True,
                        page=26,
                    ),
                    pages=[26],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    s_res_cols,
                    _build_supp_fin_rows({1: 300}, {1: 300}, overall=True, page=29),
                    pages=[29],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 200, 11: 500, 20: 20, 21: 60, 24: 100, 25: 100},
                        {1: 200, 11: 560, 20: 35, 21: 45, 24: 130, 25: 130},
                        page=40,
                    ),
                    pages=[40],
                    supplement=1,
                ),
                Table(
                    "result",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    s_res_cols,
                    _build_supp_result_rows(
                        {1: 100, 11: 800, 20: 10, 21: 30},
                        {1: 100, 11: 860, 20: 10, 21: 30},
                        page=45,
                    ),
                    pages=[45],
                    supplement=1,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "11160", None, "Informationstechnik"),
                    [],
                    s_fin_cols,
                    _build_supp_fin_rows({1: 200}, {1: 200}, page=41),
                    pages=[41],
                    supplement=1,
                ),
            ],
            pages=60,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    fake_db = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 120, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 60, None, 1, 1, supp),
        ]
    )
    res = release(
        fake_db,  # type: ignore[arg-type]
        _make_instance(tmp_path),
        released_by="Tester",
        out_dir=tmp_path / "out",
        released_at=NOW,
        corrections=(
            SupplementUnit(
                plan_year=2026,
                supplement=1,
                statement="result",
                supplement_key="12600",
                plan_slug="produktbudget-810101",
                partial=True,
                unamended_rows=((11, 100),),
                reason="partial fire unit",
            ),
        ),
    )
    assert res.released and res.label is not None
    assert res.plans[0].applied_supplements, res.plans[0].held_back_supplements
    pub = _published_release_from_fake_db(fake_db, res.label)

    for lens in ("task", "department"):
        nodes = get_lens(pub, ARS, 2026, lens)["nodes"]
        targets = [nodes[0]]
        if lens == "department":
            targets.append(next(n for n in nodes if n["id"] == "gesamthaushalt"))
        for target in targets:
            idx_2026 = next(
                i
                for i, f in enumerate(target["figures"])
                if f["fiscal_year"] == 2026 and f["role"] == "plan"
            )
            # Row 11 (from partial leaf), row 20 (-> overall 19), row 21 (-> overall 20) all match!
            for row_no, expected_cur, expected_orig in (
                (11, 1520, 1400),
                (20, 45, 30),
                (21, 75, 90),
            ):
                k = next(e for e in target["kinds"] if e["row"] == row_no)
                assert k["amounts"][idx_2026] == expected_cur
                rep = k["replaced"][idx_2026]
                assert rep["amount_eur"] == expected_orig
                assert rep["supplement_page"] == 26
                assert rep["page"] == 98
                assert "derived" not in rep

            # Row 24 (internal transfers) has NO row in overall result plan -> stays as today
            # (single changed leaf u1 on p. 40 / orig p. 12).
            k24 = next(e for e in target["kinds"] if e["row"] == 24)
            assert k24["amounts"][idx_2026] == 130
            assert k24["replaced"][idx_2026]["page"] == 12
            assert k24["replaced"][idx_2026]["supplement_page"] == 40

    # Per-row fallback: mutate ONLY row 11 in supplement_overall by +1 EUR.
    # Row 11 (which sums partial fire unit) stays derived=True / supplement_page=None,
    # while sibling row 20 (-> overall 19) still matches p. 26!
    pub_diff_row11 = replace(
        pub,
        supplement_overall=tuple(
            replace(r, amount_eur=r.amount_eur + 1)
            if r.statement == "result" and r.row_no == 11
            else r
            for r in pub.supplement_overall
        ),
    )
    root_diff = get_lens(pub_diff_row11, ARS, 2026, "task")["nodes"][0]
    idx_diff = next(
        i
        for i, f in enumerate(root_diff["figures"])
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    k11_diff = next(e for e in root_diff["kinds"] if e["row"] == 11)
    assert k11_diff["replaced"][idx_diff]["derived"] is True
    assert k11_diff["replaced"][idx_diff]["supplement_page"] is None
    assert k11_diff["replaced"][idx_diff]["page"] == 98

    k20_ok = next(e for e in root_diff["kinds"] if e["row"] == 20)
    assert "derived" not in k20_ok["replaced"][idx_diff]
    assert k20_ok["replaced"][idx_diff]["supplement_page"] == 26
    assert k20_ok["replaced"][idx_diff]["page"] == 98

    # Original overall row 19 differs by +1 EUR -> row 20 page becomes None, supplement_page stays 26.
    pub_diff_orig19 = replace(
        pub,
        amounts=tuple(
            replace(a, replaced_amount_eur=a.replaced_amount_eur + 1)
            if (
                a.unit_slug == "gesamthaushalt"
                and a.statement == "result"
                and a.row_no == 19
                and a.replaced_amount_eur is not None
            )
            else a
            for a in pub.amounts
        ),
    )
    root_orig_diff = get_lens(pub_diff_orig19, ARS, 2026, "task")["nodes"][0]
    idx_od = next(
        i
        for i, f in enumerate(root_orig_diff["figures"])
        if f["fiscal_year"] == 2026 and f["role"] == "plan"
    )
    k20_od = next(e for e in root_orig_diff["kinds"] if e["row"] == 20)
    assert k20_od["replaced"][idx_od]["page"] is None
    assert k20_od["replaced"][idx_od]["supplement_page"] == 26
    assert "derived" not in k20_od["replaced"][idx_od]


def test_codeless_supplement_unit_matches_by_level_and_key_and_checks_previous() -> None:
    """Codeless supplement units pair with their plan unit by (level, key) with full previous checks."""
    from haushalt.structure import PlanTree, PlanUnit
    from haushalt.supplement import (
        LoadedSupplement,
        PlanCell,
        PlanLineState,
        PlanTableState,
        SupplementCell,
        SupplementLine,
        SupplementTable,
        apply_supplements,
    )

    units = {
        "gesamt": PlanUnit("gesamt", "Gesamthaushalt", None, None, "Gesamthaushalt"),
        "dept-8": PlanUnit("dept-8", "Sachbereich", "8", None, "Fire Dept", "gesamt"),
        "bg-8101": PlanUnit("bg-8101", "Budgetgruppe", "8101", None, "Fire", "dept-8"),
        "bg-9002": PlanUnit(
            "bg-9002", "Budgetgruppe", "9002", "6.1.2", "General Finance", "gesamt"
        ),
    }
    tree = PlanTree(
        units=units,
        parent={"gesamt": None, "dept-8": "gesamt", "bg-8101": "dept-8", "bg-9002": "gesamt"},
        children={
            "gesamt": ("dept-8", "bg-9002"),
            "dept-8": ("bg-8101",),
            "bg-8101": (),
            "bg-9002": (),
        },
        top_level=("gesamt",),
        root_slug="gesamt",
        has_figures=frozenset(units),
        leaves_by_unit={
            "gesamt": ("bg-8101", "bg-9002"),
            "dept-8": ("bg-8101",),
            "bg-8101": ("bg-8101",),
            "bg-9002": ("bg-9002",),
        },
        leaves=("bg-8101", "bg-9002"),
    )

    def _p_res(tid: int, slug: str, inc: int, exp: int, *, overall: bool = False) -> PlanTableState:
        exp_rn = 17 if overall else 18
        res_rn = 22 if overall else 26
        rows: list[tuple[int, int]] = [
            (1, inc),
            (10, inc),
            (11, exp),
            (exp_rn, exp),
            (res_rn, inc - exp),
        ]
        if not overall:
            rows.append((23, inc - exp))
        return PlanTableState(
            tid,
            slug,
            "result",
            1,
            "exact",
            tuple(
                PlanLineState(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (10, exp_rn, 22, 23, 26),
                    (),
                    f"row {rn}",
                    10,
                    (PlanCell(6, "plan", 2025, val, PLAN_SHA, 10),),
                )
                for i, (rn, val) in enumerate(rows)
            ),
        )

    def _p_fin(
        tid: int,
        slug: str,
        inv_out: int,
        comm: int,
        *,
        part: int = 1,
        extra_items: tuple[tuple[str, int], ...] = (),
    ) -> PlanTableState:
        lines: list[PlanLineState] = [
            PlanLineState(
                1,
                29,
                None,
                None,
                False,
                (),
                "Movable assets",
                20,
                (
                    PlanCell(6, "plan", 2025, inv_out, PLAN_SHA, 20),
                    PlanCell(7, "commitment", None, comm, PLAN_SHA, 20),
                ),
            ),
            PlanLineState(
                2,
                34,
                None,
                None,
                True,
                (),
                "Investing outflows",
                20,
                (
                    PlanCell(6, "plan", 2025, inv_out, PLAN_SHA, 20),
                    PlanCell(7, "commitment", None, comm, PLAN_SHA, 20),
                ),
            ),
            PlanLineState(
                3,
                35,
                None,
                None,
                True,
                (),
                "Investing balance",
                20,
                (
                    PlanCell(6, "plan", 2025, -inv_out, PLAN_SHA, 20),
                    PlanCell(7, "commitment", None, -comm, PLAN_SHA, 20),
                ),
            ),
            PlanLineState(
                4,
                36,
                None,
                None,
                True,
                (),
                "Cash balance",
                20,
                (
                    PlanCell(6, "plan", 2025, -inv_out, PLAN_SHA, 20),
                    PlanCell(7, "commitment", None, -comm, PLAN_SHA, 20),
                ),
            ),
        ]
        for idx, (item_no, amt) in enumerate(extra_items, start=5):
            lines.append(
                PlanLineState(
                    idx,
                    36,
                    item_no,
                    False,
                    False,
                    (),
                    f"Account {item_no}",
                    399,
                    (
                        PlanCell(6, "plan", 2025, amt, PLAN_SHA, 399),
                        PlanCell(7, "commitment", None, 0, PLAN_SHA, 399),
                    ),
                )
            )
        return PlanTableState(tid, slug, "financial", part, "exact", tuple(lines))

    plan_tables = [
        _p_res(1, "gesamt", 100, 300, overall=True),
        _p_res(2, "dept-8", 40, 200),
        _p_res(3, "bg-8101", 40, 200),
        _p_res(4, "bg-9002", 60, 100),
        _p_fin(5, "dept-8", 500, 0),
        _p_fin(6, "bg-8101", 500, 0),
        _p_fin(7, "bg-9002", 0, 0, part=1),
        _p_fin(
            8,
            "bg-9002",
            0,
            0,
            part=2,
            extra_items=(("6927000", 500), ("7927000", 120)),
        ),
    ]
    # [[assign]] gave bg-8101 framework code 1.2.6.00, while the supplement prints code=None, key="8101".
    plan_unit_codes = {
        "gesamt": None,
        "dept-8": None,
        "bg-8101": "1.2.6.00",
        "bg-9002": "6.1.2",
    }

    def _make_supp(
        *, prev_inv: int = 500, ov_bor_prev: int = 500, ov_bor_new: int = 400
    ) -> LoadedSupplement:
        ov_res = SupplementTable(
            10,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            "result",
            1,
            "exact",
            None,
            (18,),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (10, 17, 22),
                    (),
                    f"row {rn}",
                    18,
                    (
                        SupplementCell(4, "plan", 2025, val, "previous"),
                        SupplementCell(7, "plan", 2025, val, "new"),
                    ),
                )
                for i, (rn, val) in enumerate(
                    [(1, 100), (10, 100), (11, 300), (17, 300), (22, -200)]
                )
            ),
        )
        ov_fin_rows = [
            (29, 500, 400, 20),
            (34, 500, 400, 20),
            (35, -500, -400, 20),
            (36, -500, -400, 21),
            (37, ov_bor_prev, ov_bor_new, 21),
            (40, 120, 120, 21),
            (43, ov_bor_prev - 120, ov_bor_new - 120, 21),
            (44, -500 + (ov_bor_prev - 120), -400 + (ov_bor_new - 120), 21),
        ]
        ov_fin = SupplementTable(
            11,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            "financial",
            1,
            "exact",
            None,
            (20, 21),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (34, 35, 36, 43, 44),
                    (),
                    f"row {rn}",
                    pg,
                    (
                        SupplementCell(4, "plan", 2025, prev_v, "previous"),
                        SupplementCell(7, "plan", 2025, new_v, "new"),
                    ),
                )
                for i, (rn, prev_v, new_v, pg) in enumerate(ov_fin_rows)
            ),
        )
        s_8101_res = SupplementTable(
            12,
            "budgetgruppe-8101",
            "Budgetgruppe",
            "8101",
            None,
            "Fire",
            "result",
            1,
            "exact",
            None,
            (45,),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (10, 18, 23, 26),
                    (),
                    f"row {rn}",
                    45,
                    (
                        SupplementCell(4, "plan", 2025, val, "previous"),
                        SupplementCell(7, "plan", 2025, val, "new"),
                    ),
                )
                for i, (rn, val) in enumerate(
                    [(1, 40), (10, 40), (11, 200), (18, 200), (23, -160), (26, -160)]
                )
            ),
        )
        s_8101_fin = SupplementTable(
            13,
            "budgetgruppe-8101",
            "Budgetgruppe",
            "8101",
            None,
            "Fire",
            "financial",
            1,
            "exact",
            None,
            (46, 47, 48),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (34, 35, 36),
                    (),
                    f"row {rn}",
                    47,
                    (
                        SupplementCell(4, "plan", 2025, p25, "previous"),
                        SupplementCell(6, "plan", 2025, n25, "new"),
                        SupplementCell(7, "commitment", 2025, 0, "previous"),
                        SupplementCell(9, "commitment", 2025, n_comm, "new"),
                    ),
                )
                for i, (rn, p25, n25, n_comm) in enumerate(
                    [
                        (29, prev_inv, 400, 950),
                        (34, prev_inv, 400, 950),
                        (35, -prev_inv, -400, -950),
                        (36, -prev_inv, -400, -950),
                    ]
                )
            ),
        )
        return LoadedSupplement(
            load_id=2,
            document_id=2,
            plan_year=2025,
            supplement=1,
            title="1. Nachtrag 2025",
            official_url="https://example.invalid/n2025.pdf",
            sha256=SUPP1_SHA,
            pages=48,
            fetched_at=NOW,
            source_date=date(2025, 7, 1),
            tables=(ov_res, ov_fin, s_8101_res, s_8101_fin),
        )

    # 1. Happy path: codeless bg-8101 pairs by (level, key), commitment is preserved separately
    #    from payments, and overall row 37 attributes to unique financing leaf bg-9002.
    ev = apply_supplements(
        plan_year=2025,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes=plan_unit_codes,
        plan_tables=plan_tables,
        supplements=[_make_supp()],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev.held_back == (), ev.held_back[0].reason
    assert len(ev.applied) == 1
    assert ev.applied[0].dropped_items == 1

    t_8101_fin = next(
        t for t in ev.tables_in_force if t.unit_slug == "bg-8101" and t.statement == "financial"
    )
    r29_cells = {
        (c.kind, c.fiscal_year): c for ln in t_8101_fin.lines if ln.row_no == 29 for c in ln.cells
    }
    assert r29_cells[("plan", 2025)].amount_eur == 400
    assert r29_cells[("plan", 2025)].replaced_amount_eur == 500
    # Commitment stays in its own kind="commitment" column and is never summed into payments.
    assert r29_cells[("commitment", None)].amount_eur == 950
    assert r29_cells[("commitment", None)].replaced_amount_eur == 0

    t_9002_p1 = next(
        t
        for t in ev.tables_in_force
        if t.unit_slug == "bg-9002" and t.statement == "financial" and t.part == 1
    )
    r37 = next(ln for ln in t_9002_p1.lines if ln.row_no == 37 and ln.item_no is None)
    assert r37.cells[0].amount_eur == 400
    assert r37.cells[0].replaced_amount_eur == 500
    # M1: attributed overall financing rows are derived (not printed on a leaf table).
    assert r37.cells[0].page is None
    assert r37.cells[0].supplement_derived == "overall_attribution"
    r43 = next(ln for ln in t_9002_p1.lines if ln.row_no == 43 and ln.item_no is None)
    assert r43.cells[0].amount_eur == 280
    assert r43.cells[0].replaced_amount_eur == 380
    assert r43.cells[0].page is None
    assert r43.cells[0].supplement_derived == "overall_attribution"
    # L3: unchanged repayment items (7927000) stay on part 2 without duplicating explicit rows 40/42.
    assert not any(ln.row_no in (40, 42) and ln.item_no is None for ln in t_9002_p1.lines)
    # Unchanged repayment item 7927000 remains intact on part 2 while 6927000 (2025) was dropped.
    t_9002_p2 = next(
        t
        for t in ev.tables_in_force
        if t.unit_slug == "bg-9002" and t.statement == "financial" and t.part == 2
    )
    assert any(
        ln.item_no == "7927000" and any(c.fiscal_year == 2025 for c in ln.cells)
        for ln in t_9002_p2.lines
    )
    assert not any(
        ln.item_no == "6927000" and any(c.fiscal_year == 2025 for c in ln.cells)
        for ln in t_9002_p2.lines
    )
    assert len(ev.dropped_item_cells) == 1
    assert ev.dropped_item_cells[0].item_no == "6927000"
    assert ev.dropped_item_cells[0].amount_eur == 500

    # 2. Strict check: 1 EUR difference in bg-8101 previous still holds the supplement back.
    ev_bad_prev = apply_supplements(
        plan_year=2025,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes=plan_unit_codes,
        plan_tables=plan_tables,
        supplements=[_make_supp(prev_inv=501)],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev_bad_prev.applied == ()
    assert len(ev_bad_prev.held_back) == 1
    assert "previous differs from plan" in ev_bad_prev.held_back[0].reason

    # 3. Strict check: 1 EUR difference in overall borrowing previous refuses overall-financing attribution.
    ev_bad_ov_prev = apply_supplements(
        plan_year=2025,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes=plan_unit_codes,
        plan_tables=plan_tables,
        supplements=[_make_supp(ov_bor_prev=501)],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev_bad_ov_prev.applied == ()
    assert len(ev_bad_ov_prev.held_back) == 1
    assert "row 37" in ev_bad_ov_prev.held_back[0].reason

    # 4. Strict check: when two financial leaves split borrowing, attribution is ambiguous -> hold back.
    split_plan_tables = [
        *[
            t
            for t in plan_tables
            if not (
                t.unit_slug in ("bg-8101", "bg-9002") and t.statement == "financial" and t.part == 2
            )
        ],
        _p_fin(60, "bg-8101", 500, 0, part=2, extra_items=(("6927000", 200),)),
        _p_fin(8, "bg-9002", 0, 0, part=2, extra_items=(("6927000", 300), ("7927000", 120))),
    ]
    ev_ambig = apply_supplements(
        plan_year=2025,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes=plan_unit_codes,
        plan_tables=split_plan_tables,
        supplements=[_make_supp()],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev_ambig.applied == ()
    assert len(ev_ambig.held_back) == 1
    assert "row 37" in ev_ambig.held_back[0].reason

    # 5. M2 + M1 + L3: with a second supplement in the same year, bg-9002's attributed row 37
    #    keeps replaced_amount_eur == 500 and replaced_document_sha256 == PLAN_SHA (original plan),
    #    stays supplement_derived == "overall_attribution" with page=None, never duplicates row 40/42,
    #    and frozen get_lens reports derived=True/supplement_page=None on bg-9002 while root cites p. 28/29.
    supp2_sha = "3" * 64

    def _make_supp2() -> LoadedSupplement:
        ov_res2 = SupplementTable(
            201,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            "result",
            1,
            "exact",
            None,
            (18,),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (10, 17, 22),
                    (),
                    f"row {rn}",
                    18,
                    (
                        SupplementCell(4, "plan", 2025, val, "previous"),
                        SupplementCell(7, "plan", 2025, val, "new"),
                    ),
                )
                for i, (rn, val) in enumerate(
                    [(1, 100), (10, 100), (11, 300), (17, 300), (22, -200)]
                )
            ),
        )
        ov_fin2_rows = [
            (29, 400, 300, 28),
            (34, 400, 300, 28),
            (35, -400, -300, 28),
            (36, -400, -300, 29),
            (37, 400, 300, 29),
            (40, 120, 120, 29),
            (43, 280, 180, 29),
            (44, -120, -120, 29),
        ]
        ov_fin2 = SupplementTable(
            202,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            "financial",
            1,
            "exact",
            None,
            (28, 29),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (34, 35, 36, 43, 44),
                    (),
                    f"row {rn}",
                    pg,
                    (
                        SupplementCell(4, "plan", 2025, prev_v, "previous"),
                        SupplementCell(7, "plan", 2025, new_v, "new"),
                    ),
                )
                for i, (rn, prev_v, new_v, pg) in enumerate(ov_fin2_rows)
            ),
        )
        s2_8101_fin = SupplementTable(
            203,
            "budgetgruppe-8101",
            "Budgetgruppe",
            "8101",
            None,
            "Fire",
            "financial",
            1,
            "exact",
            None,
            (52,),
            tuple(
                SupplementLine(
                    i + 1,
                    rn,
                    None,
                    None,
                    rn in (34, 35, 36),
                    (),
                    f"row {rn}",
                    52,
                    (
                        SupplementCell(4, "plan", 2025, p25, "previous"),
                        SupplementCell(6, "plan", 2025, n25, "new"),
                        SupplementCell(7, "commitment", 2025, c25, "previous"),
                        SupplementCell(9, "commitment", 2025, c25, "new"),
                    ),
                )
                for i, (rn, p25, n25, c25) in enumerate(
                    [
                        (29, 400, 300, 950),
                        (34, 400, 300, 950),
                        (35, -400, -300, -950),
                        (36, -400, -300, -950),
                    ]
                )
            ),
        )
        return LoadedSupplement(
            load_id=3,
            document_id=3,
            plan_year=2025,
            supplement=2,
            title="2. Nachtrag 2025",
            official_url="https://example.invalid/n2025-2.pdf",
            sha256=supp2_sha,
            pages=60,
            fetched_at=NOW,
            source_date=date(2025, 10, 1),
            tables=(ov_res2, ov_fin2, s2_8101_fin),
        )

    ev2 = apply_supplements(
        plan_year=2025,
        plan_sha256=PLAN_SHA,
        tree=tree,
        plan_unit_codes=plan_unit_codes,
        plan_tables=plan_tables,
        supplements=[_make_supp(), _make_supp2()],
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert ev2.held_back == (), ev2.held_back[0].reason
    assert len(ev2.applied) == 2

    t2_9002_p1 = next(
        t
        for t in ev2.tables_in_force
        if t.unit_slug == "bg-9002" and t.statement == "financial" and t.part == 1
    )
    r37_2 = next(ln for ln in t2_9002_p1.lines if ln.row_no == 37 and ln.item_no is None)
    assert r37_2.cells[0].amount_eur == 300
    assert r37_2.cells[0].supplement == 2
    assert r37_2.cells[0].document_sha256 == supp2_sha
    assert r37_2.cells[0].page is None
    assert r37_2.cells[0].supplement_derived == "overall_attribution"
    assert r37_2.cells[0].replaced_amount_eur == 500
    assert r37_2.cells[0].replaced_document_sha256 == PLAN_SHA
    assert not any(ln.row_no in (40, 42) and ln.item_no is None for ln in t2_9002_p1.lines)

    # Verify frozen answers provenance on both root (verbatim overall p. 28) and bg-9002 (derived).
    from haushalt.answers import (
        AmountRow,
        DocumentRow,
        DroppedItemRow,
        PublishedRelease,
        ReleaseRow,
        SupplementOverallRow,
        UnitRow,
        get_lens,
        get_unit,
    )

    pub_amounts = tuple(
        AmountRow(
            ars=ARS,
            plan_year=2025,
            statement=tbl.statement,
            unit_slug=tbl.unit_slug,
            part=tbl.part,
            position=ln.position,
            row_no=ln.row_no,
            item_no=ln.item_no,
            breakdown=ln.breakdown,
            is_total=ln.is_total,
            account_groups=ln.account_groups,
            label=ln.label,
            column_no=c.column_no,
            kind=c.kind,
            fiscal_year=c.fiscal_year,
            amount_eur=c.amount_eur,
            check_status=tbl.check_status,
            document_sha256=c.document_sha256,
            page=c.page,
            supplement=c.supplement,
            replaced_amount_eur=c.replaced_amount_eur,
            replaced_document_sha256=c.replaced_document_sha256,
            replaced_page=c.replaced_page,
            supplement_derived=c.supplement_derived,
        )
        for tbl in ev2.tables_in_force
        for ln in tbl.lines
        for c in ln.cells
    )
    pub_dropped = tuple(
        DroppedItemRow(
            ars=ARS,
            plan_year=2025,
            statement=d.statement,
            unit_slug=d.unit_slug,
            part=d.part,
            position=d.position,
            row_no=d.row_no,
            item_no=d.item_no,
            breakdown=d.breakdown,
            is_total=d.is_total,
            account_groups=d.account_groups,
            label=d.label,
            column_no=d.column_no,
            kind=d.kind,
            fiscal_year=d.fiscal_year,
            amount_eur=d.amount_eur,
            check_status=d.check_status,
            document_sha256=d.document_sha256,
            page=d.page,
            supplement=d.supplement,
            supplement_document_sha256=d.supplement_document_sha256,
            supplement_page=d.supplement_page,
        )
        for d in ev2.dropped_item_cells
    )
    pub_overall = tuple(
        SupplementOverallRow(
            ars=ARS,
            plan_year=2025,
            statement=ov.statement,
            supplement=ov.supplement,
            row_no=ov.row_no,
            column_no=ov.column_no,
            kind=ov.kind,
            fiscal_year=ov.fiscal_year,
            amount_eur=ov.amount_eur,
            document_sha256=ov.document_sha256,
            page=ov.page,
        )
        for ov in ev2.overall_cells
    )
    pub_docs = (
        DocumentRow(
            plan_year=2025,
            kind="budget_plan",
            title="Haushaltsplan 2025",
            official_url="https://example.invalid/p2025.pdf",
            sha256=PLAN_SHA,
            pages=400,
            fetched_at=NOW,
            tables=6,
            held_back=0,
        ),
        DocumentRow(
            plan_year=2025,
            kind="supplementary_budget",
            title="1. Nachtrag 2025",
            official_url="https://example.invalid/n2025.pdf",
            sha256=SUPP1_SHA,
            pages=48,
            fetched_at=NOW,
            tables=4,
            held_back=0,
            supplement=1,
            source_date=date(2025, 7, 1),
        ),
        DocumentRow(
            plan_year=2025,
            kind="supplementary_budget",
            title="2. Nachtrag 2025",
            official_url="https://example.invalid/n2025-2.pdf",
            sha256=supp2_sha,
            pages=60,
            fetched_at=NOW,
            tables=3,
            held_back=0,
            supplement=2,
            source_date=date(2025, 10, 1),
        ),
    )
    pub_units = tuple(
        UnitRow(
            plan_year=2025,
            slug=u.slug,
            level=u.level,
            key=u.key,
            code=plan_unit_codes.get(u.slug),
            name=u.name,
            parent_slug=tree.parent[u.slug],
        )
        for u in tree.units.values()
    )
    pub = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-22.1",
            released_at=NOW,
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Musterstadt",
            note=None,
        ),
        documents=pub_docs,
        units=pub_units,
        amounts=pub_amounts,
        dropped_items=pub_dropped,
        supplement_overall=pub_overall,
        profile=SCHLESWIG_HOLSTEIN,
    )
    lens_nodes = {n["id"]: n for n in get_lens(pub, ARS, 2025, "department")["nodes"]}
    root_fin = next(
        f
        for f in lens_nodes["root"]["financial"]
        if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert root_fin["borrowing"] == 300
    assert root_fin["repayment"] == 120
    assert root_fin["replaced"]["borrowing"] == 500
    assert root_fin["replaced"]["supplement_page"] == 28
    assert "derived" not in root_fin["replaced"]

    leaf_fin = next(
        f
        for f in lens_nodes["bg-9002"]["financial"]
        if f["fiscal_year"] == 2025 and f["role"] == "plan"
    )
    assert leaf_fin["borrowing"] == 300
    assert leaf_fin["repayment"] == 120
    assert leaf_fin["replaced"]["borrowing"] == 500
    assert leaf_fin["replaced"]["document_sha256"] == PLAN_SHA
    assert leaf_fin["replaced"]["derived"] is True
    assert leaf_fin["replaced"]["supplement_page"] is None

    unit_9002 = get_unit(pub, ARS, 2025, "bg-9002")
    p1_tbl = next(
        t for t in unit_9002["tables"] if t["statement"] == "financial" and t["part"] == 1
    )
    r37_line = next(ln for ln in p1_tbl["lines"] if ln["row"] == 37 and ln["item"] is None)
    assert r37_line["replaced"][0]["derived"] is True
    assert r37_line["replaced"][0]["supplement_page"] is None
    assert r37_line["replaced"][0]["amount_eur"] == 500
    assert r37_line["replaced"][0]["document_sha256"] == PLAN_SHA


def test_e2_new_financing_row_unchanged_cells_carry_supplement_number(tmp_path: Path) -> None:
    """E2: unchanged zero cells of a supplement-added financing row carry the supplement number."""
    plan = _base_plan_reading(with_extra_financing=True)
    res_cols = _supp_result_cols(2026)
    fin_cols = _supp_fin_cols(2026)

    supp_fin_rows = _build_supp_fin_rows(
        {1: 100, 10: 900, 37: 5000, 38: 0, 40: 400, 41: 0},
        {1: 100, 10: 900, 37: 2000, 38: 0, 40: 350, 41: 0},
        include_financing=True,
        page=6,
    )
    supp = map_reading(
        Reading(
            tables=[
                Table(
                    "result",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_result_rows(
                        {1: 300, 11: 1400}, {1: 300, 11: 1400}, overall=True, page=2
                    ),
                    pages=[2],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("", None, None, ""),
                    [],
                    res_cols,
                    _build_supp_fin_rows(
                        {1: 300, 10: 1400, 29: 1000, 37: 5000, 38: 0, 40: 400, 41: 0},
                        {1: 300, 10: 1400, 29: 1000, 37: 2000, 38: 0, 40: 350, 41: 0},
                        overall=True,
                        page=3,
                    ),
                    pages=[3],
                    supplement=1,
                    overall=True,
                ),
                Table(
                    "financial",
                    2026,
                    Unit("Produkt", "12600", None, "Brandschutz"),
                    [],
                    fin_cols,
                    supp_fin_rows,
                    pages=[6],
                    supplement=1,
                ),
            ],
            pages=10,
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    corrs: tuple[Correction, ...] = (
        Assign(plan_year=2026, slug="produktbudget-810101", code="1.2.6.00", reason="Fire"),
    )

    db_supp = _FakeReleaseDB(
        [
            (1, 2026, "budget_plan", "Haushaltsplan 2026", PLAN_SHA, 30, None, None, None, plan),
            (2, 2026, "supplementary_budget", "1. Nachtrag 2026", SUPP1_SHA, 10, None, 1, 1, supp),
        ]
    )
    res_supp = release(
        db_supp,  # type: ignore[arg-type]
        _make_instance(tmp_path / "supp"),
        released_by="Tester",
        out_dir=tmp_path / "rel_supp",
        released_at=NOW,
        corrections=corrs,
    )
    assert res_supp.released and res_supp.label is not None

    pub = _published_release_from_fake_db(db_supp, res_supp.label)
    supp_doc_rows = [
        row
        for row in pub.amounts
        if row.unit_slug == "produktbudget-810101"
        and row.statement == "financial"
        and row.row_no in (38, 41)
        and row.document_sha256 == SUPP1_SHA
    ]
    assert supp_doc_rows, "Expected supplement-added zero cells for rows 38 and 41"
    for row in supp_doc_rows:
        assert row.supplement == 1, (
            f"Row {row.row_no} col {row.column_no} carries supplement document {SUPP1_SHA} "
            f"and page {row.page} but supplement={row.supplement!r}"
        )
