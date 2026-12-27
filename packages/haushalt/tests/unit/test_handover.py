"""Unit tests for the core handover contract, evidence fields, item kinds,
form-free readings, two-year budgets, and L1 framework-code assignment rules.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from haushalt import release as release_mod
from haushalt.answers import (
    AmountRow,
    CorrectionRow,
    DocumentRow,
    HeldBackRow,
    PublishedRelease,
    UnitRow,
    get_budget,
    get_plan,
    get_unit,
    list_documents,
)
from haushalt.caveats import build_caveats_answer, compute_caveat_checks
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import (
    Amend,
    AreaConfig,
    Assign,
    CorrectionsError,
    FrameworkConfig,
    HoldBack,
    InstanceConfig,
    InstanceConfigError,
    Refile,
    load_source,
)
from haushalt.load import (
    LoadError,
    map_reading,
    read_document,
    resolve_reader,
)
from haushalt.release import AMOUNTS_COLUMNS, DOCUMENTS_COLUMNS, write_release_files
from haushalt.schedules import reconcile_schedules
from haushalt.statement_checks import compute_accounts_column_checks, compute_cash_checks
from haushalt.structure import (
    TableAmount,
    TableLine,
    apply_amends_to_table,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN, InvalidFrameworkCodeError
from malenter.freeze import ReleaseRow
from malenter.reading import Column, Item, Reading, Row, SubRow, Table, Unit
from malenter.statement_checks import check

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_instance(tmp_path: Path) -> InstanceConfig:
    return InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        datasets={},
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(key_levels=("Produktgruppe", "Produkt")),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )


def _complete_result_rows(
    cols: list[Column],
    income: int,
    expenses: int,
    *,
    page: int | None = 10,
    source_line_start: int | None = None,
) -> dict[int, Row]:
    """Build a valid 26-row partial result table whose totals check ``exact``."""
    net = income - expenses
    by_row: dict[int, int] = dict.fromkeys(range(1, 27), 0)
    by_row[1] = income
    by_row[10] = income
    by_row[11] = expenses
    by_row[18] = expenses
    by_row[19] = net
    by_row[23] = net
    by_row[26] = net
    rows: dict[int, Row] = {}
    for offset, rno in enumerate(range(1, 27)):
        val = by_row[rno]
        rows[rno] = Row(
            number=rno,
            words=[f"Zeile {rno}"],
            groups=[],
            amounts={c.number: val for c in cols},
            page=page,
            source_line=None if source_line_start is None else source_line_start + offset,
        )
    return rows


def _read_form_free_csv(csv_text: str, *, statement: str = "result") -> Reading:
    """Minimal CSV reader for form-free flat tables (product x account x amount).

    Lives strictly in tests (requirement 7 of hh-core-handover): proves that
    the core handover format, checker, mapper, release export and API accept a
    form-free table with 1-based ``source_line`` evidence.

    CSV columns: ``unit_level,unit_key,unit_code,unit_name,product,account,label,plan_2026``
    Optional summary row: ``unit_level == "TOTAL"`` sets ``printed_totals`` on the
    preceding unit's table.
    """
    cols = [Column(number=1, kind="plan", year=2026)]
    items_by_unit: dict[Unit, list[Item]] = {}
    totals_by_unit: dict[Unit, dict[int, int]] = {}
    last_unit: Unit | None = None

    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    for line_no, rec in enumerate(reader, start=2):
        level = (rec["unit_level"] or "").strip()
        if level == "TOTAL":
            assert last_unit is not None
            totals_by_unit[last_unit] = {1: int(rec["plan_2026"])}
            continue
        unit = Unit(
            level=level,
            key=(rec["unit_key"] or "").strip() or None,
            code=(rec["unit_code"] or "").strip() or None,
            name=(rec["unit_name"] or "").strip(),
        )
        last_unit = unit
        acct = (rec["account"] or "").strip()
        prod = (rec["product"] or "").strip() or None
        items_by_unit.setdefault(unit, []).append(
            Item(
                number=acct,
                row=None,
                words=[(rec["label"] or "").strip()],
                amounts={1: int(rec["plan_2026"])},
                page=None,
                source_line=line_no,
                item_kind="account",
                account=acct,
                product=prod,
            )
        )

    tables: list[Table] = []
    for unit, unit_items in items_by_unit.items():
        source_lines = sorted({it.source_line for it in unit_items if it.source_line is not None})
        tables.append(
            Table(
                statement=statement,
                year=2026,
                unit=unit,
                parents=[],
                columns=cols,
                rows={},
                items=unit_items,
                pages=[],
                source_lines=source_lines,
                form_free=True,
                printed_totals=totals_by_unit.get(unit, {}),
            )
        )
    return Reading(tables=tables, pages=0)


# ---------------------------------------------------------------------------
# Requirement 1: Core handover format & source-configured reader dispatch
# ---------------------------------------------------------------------------


def test_source_config_parses_reader_and_defaults_to_budget_pdf(tmp_path: Path) -> None:
    """``[load].reader`` defaults to ``budget_pdf``, accepts explicit values and rejects bad types."""
    sources = tmp_path / "sources"
    sources.mkdir()
    for stem, extra in (
        ("default", ""),
        ("explicit", '[load]\nreader = "budget_pdf"\n'),
        ("bad", '[load]\nreader = ""\n'),
    ):
        (sources / f"{stem}.toml").write_text(
            f'id = "{stem}"\ntitle = "T"\npublisher = "P"\naddress = "https://example.invalid/"\n{extra}',
            encoding="utf-8",
        )
        (sources / f"{stem}.state.json").write_text(
            json.dumps({"source": stem, "documents": []}), encoding="utf-8"
        )

    assert load_source(tmp_path, "default").reader == "budget_pdf"
    assert load_source(tmp_path, "explicit").reader == "budget_pdf"
    with pytest.raises(InstanceConfigError, match=r"load\.reader"):
        load_source(tmp_path, "bad")


def test_resolve_reader_and_read_document_dispatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``resolve_reader`` maps configured names and ``read_document`` invokes the sandboxed reader."""
    spec = resolve_reader("budget_pdf")
    assert spec.entry_point == "budget_pdf.plans:read_document"
    assert spec.intake_kind == "pdf"

    with pytest.raises(ValueError, match="Unknown budget reader"):
        resolve_reader("unknown_format_reader")

    sample_file = tmp_path / "sample.pdf"
    sample_file.write_bytes(b"%PDF-1.7\n")

    seen: list[tuple[Path, str, str]] = []
    cols = [Column(number=1, kind="plan", year=2026)]
    stub_reading = Reading(
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produktgruppe", "111", "1.1.1", "Steuerung"),
                parents=[],
                columns=cols,
                rows=_complete_result_rows(cols, 500, 400, page=1),
                pages=[1],
            )
        ],
        pages=1,
    )

    def _fake_run_reader(
        path: Path,
        entry_point: str,
        _kwargs: Mapping[str, Any] | None = None,
        *,
        kind: str,
        **_rest: Any,
    ) -> Reading:
        seen.append((path, entry_point, kind))
        return stub_reading

    monkeypatch.setattr("haushalt.load.run_reader_in_sandbox", _fake_run_reader)
    reading, sha, size, parser_name, parser_ver = read_document(
        sample_file, profile=SCHLESWIG_HOLSTEIN, reader="budget_pdf"
    )
    assert reading is stub_reading
    assert len(sha) == 64
    assert size == 9
    assert parser_name == "budget_pdf"
    assert parser_ver
    assert seen == [(sample_file, "budget_pdf.plans:read_document", "pdf")]


# ---------------------------------------------------------------------------
# Requirement 2 & 4: Evidence (page vs source_line) & item_kind/account/product
# ---------------------------------------------------------------------------


def test_map_reading_classifies_item_kinds_and_preserves_evidence() -> None:
    """``map_reading`` records ``item_kind``, ``account``, ``product`` and ``page``/``source_line``."""
    cols = [Column(number=1, kind="plan", year=2026)]
    rows = _complete_result_rows(cols, 1000, 400, page=None, source_line_start=10)
    rows[1].items.extend(
        [
            Item(
                number="4012000",
                row=1,
                words=["Grundsteuer B"],
                amounts={1: 600},
                page=None,
                source_line=11,
            ),
            Item(
                number="11120",
                row=1,
                words=["Produkt Steuerung"],
                amounts={1: 400},
                page=None,
                source_line=12,
            ),
        ]
    )
    tbl = Table(
        statement="result",
        year=2026,
        unit=Unit("Produktgruppe", "111", "1.1.1", "Steuerung"),
        parents=[],
        columns=cols,
        rows=rows,
        subrows={
            "35a": SubRow(
                code="35a",
                words=["Einzahlungen"],
                groups=[],
                amounts={1: 100},
                page=None,
                source_line=13,
            )
        },
        pages=[],
        source_lines=list(range(10, 36)),
    )
    mapped = map_reading(Reading(tables=[tbl], pages=0), profile=SCHLESWIG_HOLSTEIN)
    assert len(mapped.tables) == 1
    mt = mapped.tables[0]
    assert mt.pages == ()
    assert mt.source_lines == tuple(range(10, 36))
    assert mt.form_free is False

    by_item = {ln.item_no: ln for ln in mt.lines if ln.item_no is not None}
    assert (
        by_item["4012000"].item_kind,
        by_item["4012000"].account,
        by_item["4012000"].product,
    ) == (
        "account",
        "4012000",
        None,
    )
    assert (by_item["4012000"].page, by_item["4012000"].source_line) == (None, 11)

    assert (by_item["11120"].item_kind, by_item["11120"].account, by_item["11120"].product) == (
        "product",
        None,
        "11120",
    )
    assert (by_item["11120"].page, by_item["11120"].source_line) == (None, 12)

    assert (by_item["35a"].item_kind, by_item["35a"].account, by_item["35a"].product) == (
        "subrow",
        None,
        None,
    )
    assert (by_item["35a"].page, by_item["35a"].source_line) == (None, 13)

    # Model-form row itself carries null item_kind/account/product.
    row1 = next(ln for ln in mt.lines if ln.row_no == 1 and ln.item_no is None)
    assert (row1.item_kind, row1.account, row1.product) == (None, None, None)
    assert (row1.page, row1.source_line) == (None, 10)


# ---------------------------------------------------------------------------
# Requirement 3: structure.apply_amends_to_table works on core models directly
# ---------------------------------------------------------------------------


def test_apply_amends_to_table_works_without_budget_pdf_and_preserves_fields() -> None:
    """``apply_amends_to_table`` runs on core ``malenter.reading`` + ``statement_checks``."""
    cols = [Column(number=6, kind="plan", year=2026)]
    rows = _complete_result_rows(cols, 1000, 400, page=42)
    # Break row 26 by -50 so the table fails before amend and passes after amend.
    lines: list[TableLine] = []
    for pos, r in enumerate(rows.values(), start=1):
        amt_val = 550 if r.number == 26 else r.amounts[6]
        lines.append(
            TableLine(
                line_id=pos,
                position=pos,
                row_no=r.number,
                item_no=None,
                breakdown=None,
                is_total=r.number in SCHLESWIG_HOLSTEIN.totals("result"),
                account_groups=(),
                label=r.label,
                page=42,
                amounts=(
                    TableAmount(column_no=6, kind="plan", fiscal_year=2026, amount_eur=amt_val),
                ),
            )
        )
    # Add one breakdown account line below row 1 to verify item_kind/account preserved.
    lines.insert(
        1,
        TableLine(
            line_id=99,
            position=99,
            row_no=1,
            item_no="4012000",
            breakdown=True,
            is_total=False,
            account_groups=(),
            label="Grundsteuer B",
            page=42,
            amounts=(TableAmount(column_no=6, kind="plan", fiscal_year=2026, amount_eur=1000),),
            item_kind="account",
            account="4012000",
            product=None,
        ),
    )

    amend = Amend(
        plan_year=2026,
        statement="result",
        level="Produktgruppe",
        key="111",
        page=42,
        row=26,
        column=6,
        printed=550,
        corrected=600,
        note="Druckfehler in Zeile 26.",
    )
    res = apply_amends_to_table(
        statement="result",
        plan_year=2026,
        overall=False,
        pages=(42,),
        check_notes=None,
        lines=lines,
        amends=(amend,),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert res.check_status == "exact"
    assert len(res.applied) == 1
    item_line = next(ln for ln in res.lines if ln.item_no == "4012000")
    assert (item_line.item_kind, item_line.account, item_line.product) == (
        "account",
        "4012000",
        None,
    )


# ---------------------------------------------------------------------------
# Requirement 5 & 7: Form-free readings (sums_only / unchecked / failed)
# ---------------------------------------------------------------------------


def test_form_free_csv_reading_sums_only_unchecked_and_failed(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Form-free CSV reading passes as ``sums_only`` or ``unchecked``, never ``exact``,
    and fails/holds back when printed totals disagree; API & Parquet export validate cleanly.
    """
    csv_sums_only = """
unit_level,unit_key,unit_code,unit_name,product,account,label,plan_2026
Produktgruppe,111,1.1.1,Steuerung,11120,4012000,Grundsteuer B,600
Produktgruppe,111,1.1.1,Steuerung,11120,4021000,Einkommensteuer,400
TOTAL,,,,,,Summe,1000
"""
    csv_unchecked = """
unit_level,unit_key,unit_code,unit_name,product,account,label,plan_2026
Produktgruppe,111,1.1.1,Steuerung,11120,4012000,Grundsteuer B,600
Produktgruppe,111,1.1.1,Steuerung,11120,4021000,Einkommensteuer,400
"""
    csv_failed = """
unit_level,unit_key,unit_code,unit_name,product,account,label,plan_2026
Produktgruppe,111,1.1.1,Steuerung,11120,4012000,Grundsteuer B,600
Produktgruppe,111,1.1.1,Steuerung,11120,4021000,Einkommensteuer,400
TOTAL,,,,,,Summe,900
"""
    # 1. With matching printed totals -> sums_only (never exact).
    r_sums = _read_form_free_csv(csv_sums_only)
    assert check(r_sums.tables[0], profile=SCHLESWIG_HOLSTEIN).status == "sums_only"
    m_sums = map_reading(r_sums, profile=SCHLESWIG_HOLSTEIN)
    assert m_sums.status_counts["sums_only"] == 1
    assert m_sums.status_counts["exact"] == 0
    assert m_sums.tables[0].form_free is True
    assert m_sums.tables[0].pages == ()
    assert m_sums.tables[0].source_lines == (2, 3)

    # 2. Without printed totals -> unchecked (never exact).
    r_unch = _read_form_free_csv(csv_unchecked)
    assert check(r_unch.tables[0], profile=SCHLESWIG_HOLSTEIN).status == "unchecked"
    m_unch = map_reading(r_unch, profile=SCHLESWIG_HOLSTEIN)
    assert m_unch.status_counts["unchecked"] == 1
    assert m_unch.status_counts["exact"] == 0

    # 3. With wrong printed totals -> failed (held back).
    r_fail = _read_form_free_csv(csv_failed)
    verdict_fail = check(r_fail.tables[0], profile=SCHLESWIG_HOLSTEIN)
    assert verdict_fail.status == "failed"
    assert verdict_fail.findings[0].computed == 1000
    assert verdict_fail.findings[0].printed == 900
    m_fail = map_reading(r_fail, profile=SCHLESWIG_HOLSTEIN)
    assert m_fail.status_counts["failed"] == 1
    assert "failed" not in release_mod.ALLOWED_CHECK_STATUSES

    # 4. Build an in-memory PublishedRelease from the sums_only and unchecked tables,
    #    export CSV/Parquet/datapackage, and validate frozen API answers against OpenAPI.
    sha = "f" * 64
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    ars = "999990000000"
    for status_label, mapped in (("sums_only", m_sums), ("unchecked", m_unch)):
        tbl = mapped.tables[0]
        amounts = tuple(
            AmountRow(
                ars=ars,
                plan_year=2026,
                statement=tbl.statement,
                unit_slug="produktgruppe-111",
                part=1,
                position=ln.position,
                row_no=ln.row_no,
                item_no=ln.item_no,
                breakdown=ln.breakdown,
                is_total=ln.is_total,
                account_groups=ln.account_groups,
                label=ln.label,
                column_no=amt.column_no,
                kind=amt.kind,
                fiscal_year=amt.fiscal_year,
                amount_eur=amt.amount_eur,
                check_status=tbl.check_status,
                document_sha256=sha,
                page=ln.page,
                item_kind=ln.item_kind,
                account=ln.account,
                product=ln.product,
                source_line=ln.source_line,
            )
            for ln in tbl.lines
            for amt in ln.amounts
        )
        doc = DocumentRow(
            plan_year=2026,
            kind="budget_plan",
            title=f"Form-free CSV {status_label}",
            official_url="https://example.invalid/budget.csv",
            sha256=sha,
            pages=0,
            fetched_at=now,
            tables=1,
            held_back=0,
            source_lines=4 if status_label == "sums_only" else 3,
        )
        unit = UnitRow(
            plan_year=2026,
            slug="produktgruppe-111",
            level="Produktgruppe",
            key="111",
            code="1.1.1",
            name="Steuerung",
            parent_slug=None,
        )
        rel = PublishedRelease(
            release=ReleaseRow(
                release_id=1,
                dataset_id="haushalt",
                label="2026-12-26.1",
                released_at=now,
                licence="CC-BY-4.0",
                ars=ars,
                area_name="Musterstadt",
                note=None,
            ),
            documents=(doc,),
            units=(unit,),
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
        # Validate getUnit and listDocuments against the OpenAPI contract.
        validator = load_contract_validator(haushalt_openapi_spec)
        unit_ans = get_unit(rel, ars, 2026, "produktgruppe-111")
        validator.validate(
            "getUnit", f"/v1/budget/{ars}/plans/2026/units/produktgruppe-111", unit_ans
        )
        docs_ans = list_documents(rel, ars)
        validator.validate("listDocuments", f"/v1/budget/{ars}/documents", docs_ans)

        assert unit_ans["document"]["pages"] == 0
        assert unit_ans["document"]["source_lines"] == doc.source_lines
        t0 = unit_ans["tables"][0]
        assert t0["check"] == status_label
        assert t0["pages"] == []
        assert t0["source_lines"] == [2, 3]
        assert t0["lines"][0]["row"] is None
        assert "block" not in t0["lines"][0]
        assert t0["lines"][0]["page"] is None
        assert t0["lines"][0]["source_line"] == 2
        assert t0["lines"][0]["item_kind"] == "account"
        assert t0["lines"][0]["account"] == "4012000"
        assert t0["lines"][0]["product"] == "11120"

        # Validate CSV + Parquet export for form-free rows (null row_no and null page).
        export_dir = write_release_files(
            tmp_path / f"export_{status_label}",
            label="2026-12-26.1",
            released_at=now,
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
            note=None,
            amounts_rows=[
                (
                    a.ars,
                    a.plan_year,
                    a.statement,
                    a.unit_slug,
                    a.part,
                    a.position,
                    a.row_no,
                    a.item_no,
                    a.breakdown,
                    a.is_total,
                    list(a.account_groups),
                    a.label,
                    a.column_no,
                    a.kind,
                    a.fiscal_year,
                    a.amount_eur,
                    a.check_status,
                    a.document_sha256,
                    a.page,
                    None,
                    None,
                    None,
                    None,
                    None,
                    a.item_kind,
                    a.account,
                    a.product,
                    a.source_line,
                    None,
                )
                for a in amounts
            ],
            units_rows=[
                (
                    2026,
                    "produktgruppe-111",
                    "Produktgruppe",
                    "111",
                    "1.1.1",
                    "Steuerung",
                    None,
                    False,
                    None,
                    None,
                    None,
                )
            ],
            documents_rows=[
                (
                    2026,
                    "budget_plan",
                    doc.title,
                    doc.official_url,
                    sha,
                    0,
                    now,
                    1,
                    0,
                    None,
                    None,
                    "[]",
                    "[]",
                    [],
                    doc.source_lines,
                )
            ],
        )
        df = pl.read_parquet(export_dir / "amounts.parquet")
        assert tuple(df.columns) == AMOUNTS_COLUMNS
        assert df["row_no"].to_list() == [None, None]
        assert df["page"].to_list() == [None, None]
        assert df["source_line"].to_list() == [2, 3]
        assert df["item_kind"].to_list() == ["account", "account"]
        assert df["account"].to_list() == ["4012000", "4021000"]
        assert df["product"].to_list() == ["11120", "11120"]
        assert df["check_status"].to_list() == [status_label, status_label]
        with (export_dir / "documents.csv").open("r", encoding="utf-8", newline="") as fh:
            doc_csv = list(csv.reader(fh))
        assert tuple(doc_csv[0]) == DOCUMENTS_COLUMNS
        assert doc_csv[1][-1] == str(doc.source_lines)


# ---------------------------------------------------------------------------
# Requirement 6: Two-year budget (two plan years of one document side by side)
# ---------------------------------------------------------------------------


def test_two_year_budget_filters_by_plan_year_and_stands_side_by_side_in_api(
    tmp_path: Path,
    haushalt_openapi_spec: Path,
) -> None:
    """Two plan years (2026 & 2027) from one document (same sha256) stay distinct everywhere."""
    shared_sha = "d" * 64
    cols_26 = [Column(number=6, kind="plan", year=2026)]
    cols_27 = [Column(number=6, kind="plan", year=2027)]
    u_pg = Unit("Produktgruppe", "111", "1.1.1", "Steuerung")
    u_root = Unit("Gesamtbudget", None, None, "Gesamtbudget")

    reading = Reading(
        pages=40,
        tables=[
            Table(
                "result",
                2026,
                u_root,
                [],
                cols_26,
                _complete_result_rows(cols_26, 1000, 900, page=5),
                pages=[5],
            ),
            Table(
                "result",
                2026,
                u_pg,
                [u_root],
                cols_26,
                _complete_result_rows(cols_26, 1000, 900, page=10),
                pages=[10],
            ),
            Table(
                "result",
                2027,
                u_root,
                [],
                cols_27,
                _complete_result_rows(cols_27, 1200, 1000, page=25),
                pages=[25],
            ),
            Table(
                "result",
                2027,
                u_pg,
                [u_root],
                cols_27,
                _complete_result_rows(cols_27, 1200, 1000, page=30),
                pages=[30],
            ),
        ],
    )
    m26 = map_reading(reading, profile=SCHLESWIG_HOLSTEIN, plan_year=2026)
    m27 = map_reading(reading, profile=SCHLESWIG_HOLSTEIN, plan_year=2027)
    assert len(m26.tables) == 2 and all(t.pages in ((5,), (10,)) for t in m26.tables)
    assert len(m27.tables) == 2 and all(t.pages in ((25,), (30,)) for t in m27.tables)

    # Build a PublishedRelease with both 2026 and 2027 sharing shared_sha, each with its own
    # held-back table and correction, and freeze all answers!
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    ars = "999990000000"
    docs = (
        DocumentRow(
            plan_year=2026,
            kind="budget_plan",
            title="Doppelhaushalt 2026/2027",
            official_url="https://example.invalid/doppelhaushalt.pdf",
            sha256=shared_sha,
            pages=40,
            fetched_at=now,
            tables=2,
            held_back=1,
            held_back_tables=(
                HeldBackRow(
                    unit_slug="produktgruppe-111",
                    level="Produktgruppe",
                    key="111",
                    unit_name="Steuerung",
                    statement="financial",
                    part=1,
                    reason="2026 Finanzplan zurückgehalten",
                ),
            ),
        ),
        DocumentRow(
            plan_year=2027,
            kind="budget_plan",
            title="Doppelhaushalt 2026/2027",
            official_url="https://example.invalid/doppelhaushalt.pdf",
            sha256=shared_sha,
            pages=40,
            fetched_at=now,
            tables=2,
            held_back=0,
            corrections=(
                CorrectionRow(
                    kind="amend",
                    unit_slug="produktgruppe-111",
                    unit_level="Produktgruppe",
                    unit_key="111",
                    unit_name="Steuerung",
                    statement="result",
                    part=1,
                    page=30,
                    printed_level=None,
                    printed_key=None,
                    printed_name=None,
                    row_no=1,
                    item_no=None,
                    label="Zeile 1",
                    column_no=6,
                    fiscal_year=2027,
                    column_kind="plan",
                    printed_eur=1150,
                    corrected_eur=1200,
                    note="2027 Korrektur in Zeile 1.",
                ),
            ),
        ),
    )
    units = (
        UnitRow(
            2026,
            "gesamtbudget",
            "Gesamtbudget",
            None,
            None,
            "Gesamtbudget",
            None,
            is_whole_budget=True,
        ),
        UnitRow(
            2026, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Steuerung", "gesamtbudget"
        ),
        UnitRow(
            2027,
            "gesamtbudget",
            "Gesamtbudget",
            None,
            None,
            "Gesamtbudget",
            None,
            is_whole_budget=True,
        ),
        UnitRow(
            2027, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Steuerung", "gesamtbudget"
        ),
    )

    def _to_amounts(py: int, mapped: Any) -> list[AmountRow]:
        out: list[AmountRow] = []
        for tbl in mapped.tables:
            u_slug = mapped.units[tbl.unit_index].slug
            for ln in tbl.lines:
                for amt in ln.amounts:
                    out.append(
                        AmountRow(
                            ars=ars,
                            plan_year=py,
                            statement=tbl.statement,
                            unit_slug=u_slug,
                            part=tbl.part,
                            position=ln.position,
                            row_no=ln.row_no,
                            item_no=ln.item_no,
                            breakdown=ln.breakdown,
                            is_total=ln.is_total,
                            account_groups=ln.account_groups,
                            label=ln.label,
                            column_no=amt.column_no,
                            kind=amt.kind,
                            fiscal_year=amt.fiscal_year,
                            amount_eur=amt.amount_eur,
                            check_status=tbl.check_status,
                            document_sha256=shared_sha,
                            page=ln.page,
                            item_kind=ln.item_kind,
                            account=ln.account,
                            product=ln.product,
                            source_line=ln.source_line,
                        )
                    )
        return out

    base_rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-26.1",
            released_at=now,
            licence="CC-BY-4.0",
            ars=ars,
            area_name="Musterstadt",
            note=None,
        ),
        documents=docs,
        units=units,
        amounts=tuple(_to_amounts(2026, m26) + _to_amounts(2027, m27)),
        profile=SCHLESWIG_HOLSTEIN,
    )
    from haushalt.answers import compute_lens_unit_checks
    from haushalt.income import compute_income_checks
    from haushalt.series import (
        _load_release_context,
        compute_flow_checks,
        compute_investment_checks,
        compute_result_checks,
    )
    from haushalt.supplements_api import compute_supplement_checks

    cash_checks = compute_cash_checks(base_rel)
    acc_col_checks = compute_accounts_column_checks(base_rel)
    base_rel = PublishedRelease(
        release=base_rel.release,
        documents=base_rel.documents,
        units=base_rel.units,
        amounts=base_rel.amounts,
        profile=base_rel.profile,
        cash_checks=cash_checks,
        accounts_column_checks=acc_col_checks,
    )
    sctx = _load_release_context(base_rel, ars, include_department=True)
    cav_checks = compute_caveat_checks(base_rel, context=sctx)
    full_rel = PublishedRelease(
        release=base_rel.release,
        documents=base_rel.documents,
        units=base_rel.units,
        amounts=base_rel.amounts,
        profile=base_rel.profile,
        cash_checks=cash_checks,
        accounts_column_checks=acc_col_checks,
        income_checks=compute_income_checks(base_rel),
        flow_checks=compute_flow_checks(base_rel, context=sctx),
        investment_checks=compute_investment_checks(base_rel, context=sctx),
        result_checks=compute_result_checks(base_rel, context=sctx),
        supplement_checks=compute_supplement_checks(base_rel, context=sctx),
        caveat_checks=cav_checks,
        lens_unit_checks=compute_lens_unit_checks(base_rel),
        schedule_checks=reconcile_schedules((), profile=SCHLESWIG_HOLSTEIN).checks,
    )

    assert len(cash_checks) == 2
    assert {(c.plan_year, c.sha256) for c in cash_checks} == {
        (2026, shared_sha),
        (2027, shared_sha),
    }
    assert len(cav_checks) == 2
    assert {(c.plan_year, c.sha256) for c in cav_checks} == {(2026, shared_sha), (2027, shared_sha)}

    docs_ans = list_documents(full_rel, ars)
    assert [(d["plan_year"], d["sha256"]) for d in docs_ans["documents"]] == [
        (2027, shared_sha),
        (2026, shared_sha),
    ]
    budget_ans = get_budget(full_rel, ars)
    assert [p["plan_year"] for p in budget_ans["plans"]] == [2027, 2026]
    p26 = get_plan(full_rel, ars, 2026)
    p27 = get_plan(full_rel, ars, 2027)
    assert p26["document"]["held_back"] == 1
    assert p27["document"]["held_back"] == 0
    assert len(p27["document"]["corrections"]) == 1

    cav_ans = build_caveats_answer(full_rel, ars, require_stored_checks=True)
    assert [(d["plan_year"], d["sha256"]) for d in cav_ans["documents"]] == [
        (2027, shared_sha),
        (2026, shared_sha),
    ]

    written = freeze_release(full_rel, tmp_path / "api", spec_path=haushalt_openapi_spec)
    rel_paths = {p.relative_to(tmp_path / "api").as_posix() for p in written}
    assert f"v1/budget/{ars}/plans/2026.json" in rel_paths
    assert f"v1/budget/{ars}/plans/2027.json" in rel_paths


# ---------------------------------------------------------------------------
# Leftover L1: [[assign]] repairs unfit framework codes on ANY unit;
#              refiled-away heading emptied by [[refile]] needs no code at all
# ---------------------------------------------------------------------------


def _make_fake_eval_cursor(
    *,
    units: list[tuple[int, str, str, str | None, str | None, str, int | None]],
    tables: list[tuple[int, int, str, int, str, str | None, list[int], list[int], bool]],
    result_figures: list[tuple[int, int, str, int | None, int]],
) -> Any:
    class _FakeCur:
        def __init__(self) -> None:
            self._rows: list[Any] = []

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM haushalt.unit" in q:
                self._rows = list(units)
            elif "FROM haushalt.plan_table" in q:
                self._rows = list(tables)
            elif "FROM haushalt.line" in q:
                self._rows = list(result_figures)
            else:
                self._rows = []
            return self

        def fetchall(self) -> list[Any]:
            return list(self._rows)

        def fetchone(self) -> Any:
            return self._rows[0] if self._rows else None

    return _FakeCur()


def test_l1_assign_repairs_unfit_code_on_container_and_held_back_unit(tmp_path: Path) -> None:
    """L1: ``[[assign]]`` repairs an unfit key on a container unit with children and on a
    held-back unit, while an unrepaired unfit code on a published container aborts release.
    """
    instance = _make_instance(tmp_path)
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    loaded = release_mod._LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.pdf",
        sha256="a" * 64,
        pages=20,
        fetched_at=now,
        parser_version="0.2.0",
    )
    # Unit 2 is a container Produktgruppe with unfit key "999" (area 9 unknown in SH)
    # and child leaf Produkt 11100 below it. Unit 4 is a held-back unit with unfit key "888".
    units = [
        (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        (2, "produktgruppe-999", "Produktgruppe", "999", None, "Container", 1),
        (3, "produkt-11100", "Produkt", "11100", "1.1.1.00", "Kind", 2),
        (4, "produktgruppe-888", "Produktgruppe", "888", None, "HeldBack", 1),
    ]
    tables = [
        (10, 1, "result", 1, "exact", None, [1], [], False),
        (11, 2, "result", 1, "exact", None, [2], [], False),
        (12, 3, "result", 1, "exact", None, [3], [], False),
        (13, 4, "result", 1, "failed", "row 10 off", [4], [], False),
    ]
    figs = [
        (10, 10, "plan", 2026, 500),
        (10, 18, "plan", 2026, 400),
        (10, 26, "plan", 2026, 100),
        (11, 10, "plan", 2026, 500),
        (11, 18, "plan", 2026, 400),
        (11, 26, "plan", 2026, 100),
        (12, 10, "plan", 2026, 500),
        (12, 18, "plan", 2026, 400),
        (12, 26, "plan", 2026, 100),
    ]

    # Without [[assign]]: resolving published units raises InvalidFrameworkCodeError naming 999 & slug.
    cur = _make_fake_eval_cursor(units=units, tables=tables, result_figures=figs)
    ev_unrepaired = release_mod._evaluate_plans(cur, [loaded], instance, hold_backs=())[0]
    assert ev_unrepaired.summary.released is True
    with pytest.raises(InvalidFrameworkCodeError, match="produktgruppe-999"):
        release_mod.resolve_unit_code(
            ev_unrepaired.tree.units["produktgruppe-999"],
            instance,
            ev_unrepaired.assigned_codes_by_slug,
        )

    # With [[assign]] on BOTH container unit (has children) AND held-back unit (no released tables):
    assign_container = Assign(
        plan_year=2026,
        slug="produktgruppe-999",
        code="1.1.1",
        reason="Printed key 999 is a misprint for 111.",
    )
    assign_held_back = Assign(
        plan_year=2026,
        slug="produktgruppe-888",
        code="1.1.2",
        reason="Printed key 888 is a misprint for 112.",
    )
    ev_repaired = release_mod._evaluate_plans(
        cur,
        [loaded],
        instance,
        hold_backs=(HoldBack(plan_year=2026, slug="produktgruppe-888", reason="Unlesbar"),),
        assigns=(assign_container, assign_held_back),
    )[0]
    assert ev_repaired.summary.released is True
    assert ev_repaired.assigned_codes_by_slug == {
        "produktgruppe-999": "1.1.1",
        "produktgruppe-888": "1.1.2",
    }
    assert (
        release_mod.resolve_unit_code(
            ev_repaired.tree.units["produktgruppe-999"],
            instance,
            ev_repaired.assigned_codes_by_slug,
        )
        == "1.1.1"
    )

    # A codeless non-leaf container (no unfit code) is STILL rejected by [[assign]].
    units_codeless = [
        (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        (2, "sachbereich-1", "Sachbereich", "1", None, "Container", 1),
        (3, "produkt-11100", "Produkt", "11100", "1.1.1.00", "Kind", 2),
    ]
    cur_codeless = _make_fake_eval_cursor(
        units=units_codeless, tables=tables[:3], result_figures=figs
    )
    with pytest.raises(CorrectionsError, match="not a leaf"):
        release_mod._evaluate_plans(
            cur_codeless,
            [loaded],
            instance,
            hold_backs=(),
            assigns=(
                Assign(plan_year=2026, slug="sachbereich-1", code="1.1.1", reason="Not a leaf"),
            ),
        )


def test_l1_refiled_away_heading_with_unfit_key_needs_no_code_at_all(tmp_path: Path) -> None:
    """L1: a heading emptied by ``[[refile]]`` may carry an unfit key and needs no ``[[assign]]``."""
    instance = _make_instance(tmp_path)
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    loaded = release_mod._LoadedPlan(
        load_id=1,
        document_id=1,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.pdf",
        sha256="b" * 64,
        pages=20,
        fetched_at=now,
        parser_version="0.2.0",
    )
    # Unit 2 has an unfit key "999" and its sole table is refiled away to unit 3 ("111").
    units = [
        (1, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None),
        (2, "produktgruppe-999", "Produktgruppe", "999", None, "Fehlueberschrift", 1),
        (3, "produktgruppe-111", "Produktgruppe", "111", "1.1.1", "Steuerung", 1),
    ]
    tables = [
        (10, 1, "result", 1, "exact", None, [1], [], False),
        (11, 2, "result", 1, "exact", None, [5], [], False),
    ]
    figs = [
        (10, 10, "plan", 2026, 500),
        (10, 18, "plan", 2026, 400),
        (10, 26, "plan", 2026, 100),
        (11, 10, "plan", 2026, 500),
        (11, 18, "plan", 2026, 400),
        (11, 26, "plan", 2026, 100),
    ]
    refile = Refile(
        plan_year=2026,
        page=5,
        statement="result",
        level="Produktgruppe",
        key="111",
        reason="Misprinted heading 999 belongs to 111.",
        note="Auf Seite 5 steht 999 statt 111.",
    )
    cur = _make_fake_eval_cursor(units=units, tables=tables, result_figures=figs)
    ev = release_mod._evaluate_plans(cur, [loaded], instance, hold_backs=(), refiles=(refile,))[0]
    assert ev.summary.released is True
    assert "produktgruppe-999" not in ev.published_unit_slugs
    assert "produktgruppe-111" in ev.published_unit_slugs
    assert len(ev.summary.refiled_tables) == 1
    assert ev.summary.refiled_tables[0].from_unit_slug == "produktgruppe-999"
    assert ev.summary.refiled_tables[0].from_code is None


def test_med1_map_reading_rejects_mismatched_plan_year_on_single_year_plan() -> None:
    """MED-1: loading or mapping a 2026 plan reading under plan_year=2025 must raise LoadError."""
    cols = [Column(1, "plan", 2026)]
    tbl = Table(
        statement="result",
        year=2026,
        unit=Unit("Gesamtbudget", None, None, "Gesamtbudget"),
        parents=[],
        columns=cols,
        rows={
            1: Row(1, page=1, words=["Steuern"], amounts={1: 100}),
            10: Row(10, page=1, words=["Ordentliche Erträge"], amounts={1: 100}),
        },
        pages=[1],
        overall=True,
    )
    reading = Reading(tables=[tbl], pages=1)
    with pytest.raises(LoadError, match="2026"):
        map_reading(reading, profile=SCHLESWIG_HOLSTEIN, plan_year=2025)


def test_low3_explicit_product_kind_on_seven_digit_number_survives_load_release_and_answer(
    tmp_path: Path,
) -> None:
    """LOW-3: core does not guess item_kind by digit length, and reader-stated product survives."""
    import malenter.reading as malenter_reading

    assert not hasattr(malenter_reading, "classify_item_no")

    cols = [Column(1, "plan", 2026)]
    item = Item(
        number="1234567",
        row=1,
        source_line=5,
        words=["Seven-digit product"],
        amounts={1: 420},
        item_kind="product",
        product="1234567",
    )
    tbl = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11100", "1.1.1.00", "Steuerung"),
        parents=[],
        columns=cols,
        rows={
            1: Row(1, source_line=4, words=["Steuern"], amounts={1: 420}, items=[item]),
            10: Row(10, source_line=6, words=["Ordentliche Erträge"], amounts={1: 420}),
        },
        source_lines=[4, 5, 6],
    )
    mapped = map_reading(Reading(tables=[tbl], source_lines=6), profile=SCHLESWIG_HOLSTEIN)
    item_lines = [ln for ln in mapped.tables[0].lines if ln.item_no == "1234567"]
    assert len(item_lines) == 1
    assert item_lines[0].item_kind == "product"
    assert item_lines[0].account is None
    assert item_lines[0].product == "1234567"

    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    release = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-26.1",
            released_at=now,
            licence="CC-BY-4.0",
            note="LOW-3 test",
            ars="999990000001",
            area_name="Musterdorf",
        ),
        documents=(
            DocumentRow(
                plan_year=2026,
                kind="budget_plan",
                title="Plan 2026",
                official_url="https://example.invalid/p.csv",
                sha256="a" * 64,
                pages=0,
                fetched_at=now,
                tables=1,
                held_back=0,
                source_lines=6,
            ),
        ),
        units=(
            UnitRow(
                plan_year=2026,
                slug="produkt-11100",
                level="Produkt",
                key="11100",
                code="1.1.1.00",
                name="Steuerung",
                parent_slug=None,
            ),
        ),
        amounts=(
            AmountRow(
                ars="999990000001",
                plan_year=2026,
                statement="result",
                unit_slug="produkt-11100",
                part=1,
                position=1,
                row_no=1,
                item_no="1234567",
                breakdown=True,
                is_total=False,
                account_groups=(),
                label="Seven-digit product",
                column_no=1,
                kind="plan",
                fiscal_year=2026,
                amount_eur=420,
                check_status="exact",
                document_sha256="a" * 64,
                page=None,
                item_kind="product",
                account=None,
                product="1234567",
                source_line=5,
            ),
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    ans = get_unit(release, "999990000001", 2026, "produkt-11100")
    line = ans["tables"][0]["lines"][0]
    assert line["item_kind"] == "product"
    assert line["account"] is None
    assert line["product"] == "1234567"

    out_dir = tmp_path / "rel"
    out_dir.mkdir()
    export_dir = write_release_files(
        out_dir,
        label="2026-12-26.1",
        released_at=now,
        licence="CC-BY-4.0",
        note=None,
        ars="999990000001",
        area_name="Musterdorf",
        documents_rows=[
            (
                2026,
                "budget_plan",
                "Plan 2026",
                "https://example.invalid/p.csv",
                "a" * 64,
                0,
                now,
                1,
                0,
                None,
                None,
                "[]",
                "[]",
                [],
                6,
            )
        ],
        units_rows=[
            (
                2026,
                "produkt-11100",
                "Produkt",
                "11100",
                "1.1.1.00",
                "Steuerung",
                None,
                False,
                None,
                None,
                None,
            )
        ],
        amounts_rows=[
            (
                "999990000001",
                2026,
                "result",
                "produkt-11100",
                1,
                1,
                1,
                "1234567",
                True,
                False,
                [],
                "Seven-digit product",
                1,
                "plan",
                2026,
                420,
                "exact",
                "a" * 64,
                None,
                None,
                None,
                None,
                None,
                None,
                "product",
                None,
                "1234567",
                5,
                None,
            )
        ],
    )
    with (export_dir / "amounts.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["item_kind"] == "product"
    assert rows[0]["account"] == ""
    assert rows[0]["product"] == "1234567"
    df = pl.read_parquet(export_dir / "amounts.parquet")
    assert df["item_kind"].to_list() == ["product"]
    assert df["account"].to_list() == [None]
    assert df["product"].to_list() == ["1234567"]


def test_low4_line_based_supplement_preserves_source_line_and_replaced_evidence() -> None:
    """LOW-4: line-based plan + supplement propagate source_line, replaced_source_line,
    and supplement_source_line without crashing on page=None or turning it into 0.
    """
    from haushalt.load import OVERALL_PLAN_UNIT
    from haushalt.structure import PlanUnit, build_plan_tree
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

    # 1. _fetch_supplement_lines handles page=None, source_line=20 without TypeError.
    class _LineSuppCursor:
        def execute(self, _sql: str, _params: Any = ()) -> _LineSuppCursor:
            return self

        def fetchall(self) -> list[tuple[Any, ...]]:
            return [
                (
                    99,
                    1,
                    0,
                    1,
                    None,
                    None,
                    False,
                    ["40"],
                    "Steuern",
                    None,
                    4,
                    "plan",
                    2026,
                    100,
                    "previous",
                    None,
                    None,
                    None,
                    20,
                ),
                (
                    99,
                    1,
                    0,
                    1,
                    None,
                    None,
                    False,
                    ["40"],
                    "Steuern",
                    None,
                    7,
                    "plan",
                    2026,
                    150,
                    "new",
                    None,
                    None,
                    None,
                    20,
                ),
            ]

    fetched = release_mod._fetch_supplement_table_lines(_LineSuppCursor(), [99])  # type: ignore[arg-type]
    assert fetched[99][0].page is None
    assert fetched[99][0].source_line == 20

    # 2. apply_supplements preserves source_line / replaced_source_line / supplement_source_line.
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    plan_sha = "1" * 64
    supp_sha = "2" * 64
    u_root = PlanUnit(
        "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, result_figures=True
    )
    u_leaf = PlanUnit(
        "produkt-11100",
        "Produkt",
        "11100",
        "1.1.1.00",
        "Steuerung",
        "gesamtbudget",
        result_figures=True,
    )
    tree = build_plan_tree((u_root, u_leaf), root_levels=("Gesamtbudget",))

    def _plan_lines(base_sl: int, *, include_item: bool) -> tuple[PlanLineState, ...]:
        rows: list[PlanLineState] = [
            PlanLineState(
                position=0,
                row_no=1,
                item_no=None,
                breakdown=None,
                is_total=False,
                account_groups=("40",),
                label="Steuern",
                page=None,
                source_line=base_sl,
                cells=(PlanCell(6, "plan", 2026, 100, plan_sha, page=None, source_line=base_sl),),
            )
        ]
        if include_item:
            rows.append(
                PlanLineState(
                    position=1,
                    row_no=1,
                    item_no="4012000",
                    breakdown=True,
                    is_total=False,
                    account_groups=(),
                    label="Grundsteuer B",
                    page=None,
                    source_line=base_sl + 1,
                    item_kind="account",
                    account="4012000",
                    product=None,
                    cells=(
                        PlanCell(
                            6,
                            "plan",
                            2026,
                            100,
                            plan_sha,
                            page=None,
                            source_line=base_sl + 1,
                        ),
                    ),
                )
            )
        for idx, (rn, is_tot, lbl, val) in enumerate(
            [
                (10, True, "Ordentliche Erträge", 100),
                (11, False, "Personalaufwendungen", 40),
                (18, True, "Ordentliche Aufwendungen", 40),
                (19, True, "Ergebnis lfd.", 60),
                (23, True, "Teilergebnis", 60),
                (26, True, "Teilergebnis nach internen", 60),
            ],
            start=2,
        ):
            rows.append(
                PlanLineState(
                    position=idx,
                    row_no=rn,
                    item_no=None,
                    breakdown=None,
                    is_total=is_tot,
                    account_groups=(),
                    label=lbl,
                    page=None,
                    source_line=base_sl + idx,
                    cells=(
                        PlanCell(
                            6,
                            "plan",
                            2026,
                            val,
                            plan_sha,
                            page=None,
                            source_line=base_sl + idx,
                        ),
                    ),
                )
            )
        return tuple(rows)

    plan_tables = (
        PlanTableState(
            1, "gesamtbudget", "result", 1, "exact", _plan_lines(10, include_item=False)
        ),
        PlanTableState(
            2, "produkt-11100", "result", 1, "exact", _plan_lines(30, include_item=True)
        ),
    )

    supp_lines = (
        SupplementLine(
            position=0,
            row_no=1,
            item_no=None,
            breakdown=None,
            is_total=False,
            account_groups=("40",),
            label="Steuern",
            page=None,
            source_line=50,
            cells=(
                SupplementCell(4, "plan", 2026, 100, "previous"),
                SupplementCell(7, "plan", 2026, 150, "new"),
            ),
        ),
        SupplementLine(
            position=1,
            row_no=10,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Ordentliche Erträge",
            page=None,
            source_line=51,
            cells=(
                SupplementCell(4, "plan", 2026, 100, "previous"),
                SupplementCell(7, "plan", 2026, 150, "new"),
            ),
        ),
        SupplementLine(
            position=2,
            row_no=19,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Ergebnis lfd.",
            page=None,
            source_line=52,
            cells=(
                SupplementCell(4, "plan", 2026, 60, "previous"),
                SupplementCell(7, "plan", 2026, 110, "new"),
            ),
        ),
        SupplementLine(
            position=3,
            row_no=23,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Teilergebnis",
            page=None,
            source_line=53,
            cells=(
                SupplementCell(4, "plan", 2026, 60, "previous"),
                SupplementCell(7, "plan", 2026, 110, "new"),
            ),
        ),
        SupplementLine(
            position=4,
            row_no=26,
            item_no=None,
            breakdown=None,
            is_total=True,
            account_groups=(),
            label="Teilergebnis nach internen",
            page=None,
            source_line=54,
            cells=(
                SupplementCell(4, "plan", 2026, 60, "previous"),
                SupplementCell(7, "plan", 2026, 110, "new"),
            ),
        ),
    )
    supp = LoadedSupplement(
        load_id=2,
        document_id=2,
        plan_year=2026,
        supplement=1,
        title="1. Nachtrag 2026",
        official_url="https://example.invalid/s1.csv",
        sha256=supp_sha,
        pages=0,
        fetched_at=now,
        source_date=None,
        tables=(
            SupplementTable(
                table_id=19,
                unit_slug="gesamthaushalt",
                unit_level=OVERALL_PLAN_UNIT.level,
                unit_key=None,
                unit_code=None,
                unit_name=OVERALL_PLAN_UNIT.name,
                statement="result",
                part=1,
                check_status="exact",
                check_notes=None,
                pages=(),
                lines=(
                    SupplementLine(
                        position=0,
                        row_no=1,
                        item_no=None,
                        breakdown=None,
                        is_total=False,
                        account_groups=("40",),
                        label="Steuern",
                        page=None,
                        source_line=40,
                        cells=(
                            SupplementCell(4, "plan", 2026, 100, "previous"),
                            SupplementCell(7, "plan", 2026, 150, "new"),
                        ),
                    ),
                    SupplementLine(
                        position=1,
                        row_no=10,
                        item_no=None,
                        breakdown=None,
                        is_total=True,
                        account_groups=(),
                        label="Ordentliche Erträge",
                        page=None,
                        source_line=41,
                        cells=(
                            SupplementCell(4, "plan", 2026, 100, "previous"),
                            SupplementCell(7, "plan", 2026, 150, "new"),
                        ),
                    ),
                    SupplementLine(
                        position=2,
                        row_no=22,
                        item_no=None,
                        breakdown=None,
                        is_total=True,
                        account_groups=(),
                        label="Jahresergebnis",
                        page=None,
                        source_line=42,
                        cells=(
                            SupplementCell(4, "plan", 2026, 60, "previous"),
                            SupplementCell(7, "plan", 2026, 110, "new"),
                        ),
                    ),
                ),
            ),
            SupplementTable(
                table_id=21,
                unit_slug="gesamthaushalt",
                unit_level=OVERALL_PLAN_UNIT.level,
                unit_key=None,
                unit_code=None,
                unit_name=OVERALL_PLAN_UNIT.name,
                statement="financial",
                part=1,
                check_status="exact",
                check_notes=None,
                pages=(),
                lines=(
                    SupplementLine(
                        position=0,
                        row_no=1,
                        item_no=None,
                        breakdown=None,
                        is_total=False,
                        account_groups=("60",),
                        label="Steuern",
                        page=None,
                        source_line=45,
                        cells=(
                            SupplementCell(4, "plan", 2026, 0, "previous"),
                            SupplementCell(7, "plan", 2026, 0, "new"),
                        ),
                    ),
                ),
            ),
            SupplementTable(
                table_id=20,
                unit_slug="produkt-11100",
                unit_level="Produkt",
                unit_key="11100",
                unit_code="1.1.1.00",
                unit_name="Steuerung",
                statement="result",
                part=1,
                check_status="exact",
                check_notes=None,
                pages=(),
                lines=supp_lines,
            ),
        ),
    )

    out = apply_supplements(
        plan_year=2026,
        plan_sha256=plan_sha,
        tree=tree,
        plan_unit_codes={"gesamtbudget": None, "produkt-11100": "1.1.1.00"},
        plan_tables=plan_tables,
        supplements=(supp,),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(out.applied) == 1
    leaf_tbl = next(t for t in out.tables_in_force if t.unit_slug == "produkt-11100")
    row1 = next(ln for ln in leaf_tbl.lines if ln.row_no == 1 and ln.item_no is None)
    assert row1.page is None
    assert row1.source_line == 30
    cell1 = row1.cells[0]
    assert cell1.amount_eur == 150
    assert cell1.page is None
    assert cell1.source_line == 50
    assert cell1.replaced_page is None
    assert cell1.replaced_source_line == 30

    assert len(out.dropped_item_cells) == 1
    dropped = out.dropped_item_cells[0]
    assert dropped.page is None
    assert dropped.source_line == 31
    assert dropped.supplement_page is None
    assert dropped.supplement_source_line == 50


def test_low5_map_reading_surfaces_unproven_columns_in_check_notes() -> None:
    """LOW-5: map_reading carries unproven-column notes from form-free checks into check_notes."""
    reading = Reading(
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
                parents=[],
                columns=[
                    Column(1, "plan", 2025),
                    Column(2, "plan", 2026),
                    Column(3, "plan", 2027),
                ],
                source_lines=[2],
                form_free=True,
                items=[
                    Item(
                        "4012000",
                        None,
                        source_line=2,
                        words=["Grundsteuer B"],
                        amounts={1: 100, 2: 120, 3: 130},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 100},
            )
        ],
        source_lines=2,
    )
    mapped = map_reading(reading, plan_year=2026, profile=SCHLESWIG_HOLSTEIN)
    assert mapped.tables[0].check_status == "sums_only"
    notes = mapped.tables[0].check_notes or ""
    assert "unproven" in notes.lower()
    assert "2" in notes
    assert "3" in notes


def test_low6_two_year_reading_records_other_plan_years_and_summary_mentions_them() -> None:
    """LOW-6: loading one year of a two-year reading records and reports the skipped year(s)."""
    from haushalt.__main__ import format_summary
    from haushalt.load import LoadResult

    unit = Unit("Produkt", "11120", "1.1.1.20", "Steuern")
    reading = Reading(
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=unit,
                parents=[],
                columns=[Column(1, "plan", 2026)],
                source_lines=[2],
                form_free=True,
                items=[
                    Item(
                        "4012000",
                        None,
                        source_line=2,
                        words=["Grundsteuer B"],
                        amounts={1: 100},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 100},
            ),
            Table(
                statement="result",
                year=2027,
                unit=unit,
                parents=[],
                columns=[Column(1, "plan", 2027)],
                source_lines=[3],
                form_free=True,
                items=[
                    Item(
                        "4012000",
                        None,
                        source_line=3,
                        words=["Grundsteuer B"],
                        amounts={1: 110},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 110},
            ),
        ],
        source_lines=3,
    )
    mapped = map_reading(reading, plan_year=2026, profile=SCHLESWIG_HOLSTEIN)
    assert mapped.other_plan_years == (2027,)

    result = LoadResult(
        load_id=1,
        area_id=1,
        source_id="src",
        document_id=1,
        units=len(mapped.units),
        tables=len(mapped.tables),
        lines=mapped.line_count,
        amounts=mapped.amount_count,
        statuses=mapped.status_counts,
        other_plan_years=mapped.other_plan_years,
    )
    summary = format_summary(result)
    assert "2027" in summary
    assert "--plan-year" in summary


def test_low6_reconcile_tax_overviews_deduplicates_shared_two_year_document() -> None:
    """LOW-6: a tax overview stored under both years of a two-year document is reconciled once."""
    from haushalt.tax_overview import (
        AccountsSingleAccount,
        LoadedTaxOverviewAmount,
        LoadedTaxOverviewTable,
        reconcile_tax_overviews,
    )

    shared_sha = "a" * 64
    # A real SH tax-overview line (Grundsteuer B = account 4012000) whose printed result
    # disagrees with annual accounts, plus an unlabeled column — duplicating the table
    # would emit duplicate accounts_diffs and classified_unlabeled entries.
    amounts = (
        LoadedTaxOverviewAmount(
            position=1,
            line_code="grundsteuer_b",
            section="revenues",
            is_total=False,
            label="Grundsteuer B",
            column_pos=1,
            fiscal_year=2023,
            printed_kind="result",
            raw_kind="Ergebnis",
            footnote_marks=(),
            amount_eur=1_500_000,
        ),
        LoadedTaxOverviewAmount(
            position=1,
            line_code="grundsteuer_b",
            section="revenues",
            is_total=False,
            label="Grundsteuer B",
            column_pos=2,
            fiscal_year=2024,
            printed_kind=None,
            raw_kind=None,
            footnote_marks=(),
            amount_eur=1_550_000,
        ),
    )
    tables = [
        LoadedTaxOverviewTable(
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=shared_sha,
            document_title="Doppelhaushalt 2026/2027",
            page=12,
            unit_eur=1000,
            check_status="exact",
            check_notes=None,
            footnotes={},
            amounts=amounts,
        ),
        LoadedTaxOverviewTable(
            source_kind="budget_plan",
            source_plan_year=2027,
            source_supplement=None,
            document_sha256=shared_sha,
            document_title="Doppelhaushalt 2026/2027",
            page=12,
            unit_eur=1000,
            check_status="exact",
            check_notes=None,
            footnotes={},
            amounts=amounts,
        ),
    ]
    accounts_by_year = {
        2023: {
            "4012000": AccountsSingleAccount(
                fiscal_year=2023,
                item_no="4012000",
                amount_cents=1_600_000_00,
                document_sha256="b" * 64,
                page=5,
            )
        }
    }
    rec = reconcile_tax_overviews(
        tables,
        accounts_by_year=accounts_by_year,
        column_corrections=(),
        ars="010550028028",
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(rec.classified_unlabeled) == 1
    assert len(rec.accounts_diffs) == 1
    overview_rows = [r for r in rec.rows if r.document_sha256 == shared_sha]
    assert len(overview_rows) == 2


def test_med1_r3_system_release_tests_find_documents_in_state(tmp_path: Path) -> None:
    """MED-1: every load_reading call in the new system release tests must match the test instance state."""
    import ast
    import importlib.util

    sys_release_path = Path(__file__).resolve().parents[1] / "system" / "test_release.py"
    spec = importlib.util.spec_from_file_location("_sys_test_release_r3", sys_release_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    source_text = sys_release_path.read_text(encoding="utf-8")
    tree = ast.parse(source_text)
    target_funcs = {
        "test_l2_release_cli_fails_on_unfit_framework_code_and_succeeds_with_assign",
        "test_two_year_budget_loads_and_releases_both_plan_years_from_one_document",
    }
    checked = 0
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name not in target_funcs:
            continue
        # Execute the instance setup helper used by the test function.
        inst_dir = mod._create_test_instance(tmp_path / node.name)
        # If the test registers extra documents in state via a helper, use that helper if present.
        if (
            node.name == "test_two_year_budget_loads_and_releases_both_plan_years_from_one_document"
            and hasattr(mod, "_create_two_year_test_instance")
        ):
            inst_dir = mod._create_two_year_test_instance(tmp_path / f"{node.name}_2yr")
        src = load_source(inst_dir, "budget_documents")
        for sub in ast.walk(node):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Name)
                and sub.func.id == "load_reading"
            ):
                kw = {k.arg: k.value for k in sub.keywords if k.arg is not None}
                fname_node = kw.get("filename")
                bytes_node = kw.get("file_bytes")
                assert isinstance(fname_node, ast.Constant) and isinstance(fname_node.value, str)
                assert isinstance(bytes_node, ast.Constant) and isinstance(bytes_node.value, int)
                doc = src.find_document(fname_node.value, file_bytes=bytes_node.value)
                assert doc.bytes == bytes_node.value
                checked += 1
    assert checked == 3


def test_low2_r3_undecidable_item_marks_table_incomplete_without_refusing_document() -> None:
    """LOW-2 (r3): an undecidable item number marks only its table incomplete so good tables still load."""
    cols = [Column(6, "plan", 2026)]
    good_amounts = {1: 100, 10: 100, 11: 40, 18: 40, 19: 60, 23: 60, 26: 60}
    good_rows = {
        r: Row(r, page=2, words=[f"Zeile {r}"], amounts={6: good_amounts.get(r, 0)})
        for r in range(1, 27)
    }
    bad_rows = {
        r: Row(
            r,
            page=5,
            words=[f"Zeile {r}"],
            amounts={6: good_amounts.get(r, 0)},
            items=[Item("401200", 1, page=5, words=["Unbekannt"], amounts={6: 100})]
            if r == 1
            else [],
        )
        for r in range(1, 27)
    }
    reading = Reading(
        pages=10,
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produkt", "11100", "1.1.1.00", "Steuerung"),
                parents=[],
                columns=cols,
                rows=good_rows,
                pages=[2],
            ),
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
                parents=[],
                columns=cols,
                rows=bad_rows,
                pages=[5],
                problems=["page 5: Cannot decide item_kind for item_no='401200'"],
            ),
        ],
    )
    mapped = map_reading(reading, plan_year=2026, profile=SCHLESWIG_HOLSTEIN)
    assert len(mapped.tables) == 2
    assert mapped.tables[0].check_status == "exact"
    assert mapped.tables[1].check_status == "incomplete"
    assert "401200" in (mapped.tables[1].check_notes or "")
    for tbl in mapped.tables:
        for ln in tbl.lines:
            if ln.item_no is not None:
                assert ln.item_kind in ("account", "product", "subrow")


def test_low3_r3_line_based_supplement_overall_and_amend_through_snapshot_and_answers() -> None:
    """L1/L2: line-based supplement overall rows and amends survive snapshot, DB loader and answers."""
    from haushalt.answers import get_supplements, load_release
    from haushalt.load import OVERALL_PLAN_UNIT

    plan_sha = "1" * 64
    supp_sha = "2" * 64
    ars = "010550028028"
    ts = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    docs_rows = [
        (
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            "https://example.invalid/plan.csv",
            plan_sha,
            0,
            ts,
            2,
            0,
            None,
            None,
            "[]",
            "[]",
            [],
            50,
        ),
        (
            2026,
            "supplementary_budget",
            "1. Nachtrag 2026",
            "https://example.invalid/supp.csv",
            supp_sha,
            0,
            ts,
            2,
            0,
            1,
            None,
            "[]",
            "[]",
            [],
            45,
        ),
    ]
    units_rows = [
        (
            2026,
            "gesamthaushalt",
            OVERALL_PLAN_UNIT.level,
            None,
            None,
            "Gesamthaushalt",
            None,
            True,
            None,
            None,
            None,
        ),
        (
            2026,
            "produkt-11100",
            "Produkt",
            "11100",
            "1.1.1.00",
            "Verwaltung",
            "gesamthaushalt",
            False,
            None,
            None,
            None,
        ),
    ]
    # Overall plan rows (rows 10=income, 17=expenses, 22=result) + partial leaf rows (rows 10, 18, 26)
    # Note: row 10 and result are replaced by supplement 1 with page=None, source_line=40/42 (orig 10/12).
    amounts_rows = [
        (
            ars,
            2026,
            "result",
            "gesamthaushalt",
            1,
            1,
            10,
            None,
            None,
            True,
            [],
            "Summe der Erträge",
            4,
            "plan",
            2026,
            150,
            "exact",
            supp_sha,
            None,
            1,
            100,
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            40,
            10,
        ),
        (
            ars,
            2026,
            "result",
            "gesamthaushalt",
            1,
            2,
            17,
            None,
            None,
            True,
            [],
            "Summe der Aufwendungen",
            4,
            "plan",
            2026,
            80,
            "exact",
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            11,
            None,
        ),
        (
            ars,
            2026,
            "result",
            "gesamthaushalt",
            1,
            3,
            22,
            None,
            None,
            True,
            [],
            "Jahresergebnis",
            4,
            "plan",
            2026,
            70,
            "exact",
            supp_sha,
            None,
            1,
            20,
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            42,
            12,
        ),
        (
            ars,
            2026,
            "result",
            "produkt-11100",
            1,
            1,
            10,
            None,
            None,
            True,
            [],
            "Summe der Erträge",
            4,
            "plan",
            2026,
            150,
            "exact",
            supp_sha,
            None,
            1,
            100,
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            30,
            15,
        ),
        (
            ars,
            2026,
            "result",
            "produkt-11100",
            1,
            2,
            18,
            None,
            None,
            True,
            [],
            "Summe der Aufwendungen",
            4,
            "plan",
            2026,
            80,
            "exact",
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            16,
            None,
        ),
        (
            ars,
            2026,
            "result",
            "produkt-11100",
            1,
            3,
            26,
            None,
            None,
            True,
            [],
            "Teilergebnis",
            4,
            "plan",
            2026,
            70,
            "exact",
            supp_sha,
            None,
            1,
            20,
            plan_sha,
            None,
            None,
            None,
            None,
            None,
            32,
            17,
        ),
    ]
    supp_overall_rows = [
        (ars, 2026, "result", 1, 10, 7, "plan", 2026, 150, supp_sha, None, 40),
        (ars, 2026, "result", 1, 17, 7, "plan", 2026, 80, supp_sha, None, 41),
        (ars, 2026, "result", 1, 22, 7, "plan", 2026, 70, supp_sha, None, 42),
    ]
    corr_rows = [
        (
            2026,
            plan_sha,
            "amend",
            "produkt-11100",
            "Produkt",
            "11100",
            "Verwaltung",
            "result",
            1,
            None,
            None,
            None,
            None,
            18,
            None,
            "Summe der Aufwendungen",
            4,
            2026,
            "plan",
            90,
            80,
            "Druckfehler in Zeile 16 korrigiert.",
            "Typo in line 16 corrected.",
            False,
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
            16,
        ),
    ]

    class _FakeCursor:
        def __init__(self) -> None:
            self._last_sql = ""

        def execute(self, sql: str, params: Any = ()) -> _FakeCursor:
            self._last_sql = sql
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            if "FROM published.release" in self._last_sql:
                return (1, "haushalt", "2026-12-26.1", ts, "CC-BY-4.0", ars, "Musterstadt", None)
            if "FROM published.haushalt_topic_release" in self._last_sql:
                return None
            return None

        def fetchall(self) -> list[tuple[Any, ...]]:
            if "FROM published.haushalt_supplement_overall" in self._last_sql:
                return supp_overall_rows
            if "FROM published.haushalt_correction" in self._last_sql:
                return corr_rows
            if "FROM published.haushalt_document" in self._last_sql:
                return docs_rows
            if "FROM published.haushalt_unit" in self._last_sql:
                return units_rows
            if "FROM published.haushalt_amount" in self._last_sql:
                return amounts_rows
            return []

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *args: object) -> None:
            return None

    class _FakeConn:
        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    # 1. Drive through _build_snapshot_for_income_checks (would crash with int(None) before L1).
    line_amend = CorrectionRow(
        kind="amend",
        unit_slug="produkt-11100",
        unit_level="Produkt",
        unit_key="11100",
        unit_name="Verwaltung",
        statement="result",
        part=1,
        page=None,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=18,
        item_no=None,
        label="Summe der Aufwendungen",
        column_no=4,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=90,
        corrected_eur=80,
        note="Druckfehler in Zeile 16 korrigiert.",
        note_en="Typo in line 16 corrected.",
        source_line=16,
    )
    snap = release_mod._build_snapshot_for_income_checks(
        _FakeCursor(),  # type: ignore[arg-type]
        release_id=1,
        label="2026-12-26.1",
        released_at=ts,
        licence="CC-BY-4.0",
        ars=ars,
        area_name="Musterstadt",
        note=None,
        units_rows=units_rows,
        amounts_rows=amounts_rows,
        documents_rows=docs_rows,
        tax_rows=(),
        tax_corrections=(),
        profile=SCHLESWIG_HOLSTEIN,
        corrections_by_doc={(2026, plan_sha): [line_amend]},
    )
    assert snap is not None
    assert len(snap.supplement_overall) == 3
    assert all(row.page is None for row in snap.supplement_overall)
    assert [row.source_line for row in snap.supplement_overall] == [40, 41, 42]

    # 2. Drive through load_release (reads both published.haushalt_correction and
    #    published.haushalt_supplement_overall from DB cursor).
    loaded_rel = load_release(
        _FakeConn(),  # type: ignore[arg-type]
        "2026-12-26.1",
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert [row.source_line for row in loaded_rel.supplement_overall] == [40, 41, 42]
    plan_doc_row = next(d for d in loaded_rel.documents if d.kind == "budget_plan")
    assert len(plan_doc_row.corrections) == 1
    assert plan_doc_row.corrections[0].page is None
    assert plan_doc_row.corrections[0].source_line == 16

    # 3. Drive through get_plan and get_supplements and validate against the OpenAPI contract.
    plan_payload = get_plan(loaded_rel, ars, 2026)
    validator = load_contract_validator()
    validator.validate("getPlan", f"/v1/budget/{ars}/plans/2026", plan_payload)
    # Correction carries page=None and source_line=16.
    doc_corrs = plan_payload["document"]["corrections"]
    assert len(doc_corrs) == 1
    assert doc_corrs[0]["page"] is None
    assert doc_corrs[0]["source_line"] == 16
    # Overall total provenance carries line evidence and is NOT marked derived or dropped!
    plan_total = next(t for t in plan_payload["totals"] if t["fiscal_year"] == 2026)
    rep = plan_total["replaced"]
    assert rep is not None
    assert rep["page"] is None
    assert rep["source_line"] == 10
    assert rep["supplement_page"] is None
    assert rep["supplement_source_line"] == 40
    assert "derived" not in rep

    supp_payload = get_supplements(loaded_rel, ars, require_stored_checks=False)
    validator.validate("getSupplements", f"/v1/budget/{ars}/supplements", supp_payload)
    res_section = supp_payload["plans"][0]["result_totals"]
    assert res_section["supplement_page"] is None
    assert res_section["supplement_source_line"] == 40
    assert res_section["original_source_line"] == 10
    income_row = next(r for r in res_section["rows"] if r["key"] == "income")
    assert income_row["supplement_page"] is None
    assert income_row["supplement_source_line"] == 40
    assert income_row["original_source_line"] == 10
    expenses_row = next(r for r in res_section["rows"] if r["key"] == "expenses")
    assert expenses_row["supplement_page"] is None
    assert expenses_row["supplement_source_line"] == 41
    assert expenses_row["original_source_line"] == 11
    result_row = next(r for r in res_section["rows"] if r["key"] == "result")
    assert result_row["supplement_page"] is None
    assert result_row["supplement_source_line"] == 42
    assert result_row["original_source_line"] == 12


def test_rv1_low7_low8_amend_and_refile_source_line_written_to_db_and_snapshot() -> None:
    """LOW-7 & LOW-8: amend and refile with source_line (page=None) keep source_line in DB insert and snapshot."""
    from haushalt.structure import PlanTree

    executed: list[tuple[str, Any]] = []

    class _RecordingCursor:
        def execute(self, sql: str, params: Any = ()) -> _RecordingCursor:
            executed.append((sql, params))
            return self

        def executemany(self, sql: str, seq: Any) -> _RecordingCursor:
            executed.append((sql, list(seq)))
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return []

    instance = InstanceConfig(
        root=Path(),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
        area=AreaConfig(ars="010550028028", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(key_levels=("Produktgruppe", "Produkt")),
    )
    empty_tree = PlanTree(
        units={},
        parent={},
        children={},
        top_level=(),
        root_slug=None,
        has_figures=frozenset(),
        leaves_by_unit={},
        leaves=(),
    )
    line_refile = release_mod.RefiledTable(
        plan_year=2026,
        page=None,
        statement="result",
        from_unit_slug="produkt-11100",
        from_level="Produkt",
        from_key="11100",
        from_unit_name="Verwaltung",
        to_unit_slug="produkt-11200",
        to_level="Produkt",
        to_key="11200",
        to_unit_name="Personal",
        reason="wrong_unit",
        note="Tabelle in Zeile 22 falsch zugeordnet.",
        note_en="Table on line 22 misfiled.",
        source_line=22,
    )
    line_amend = release_mod.AmendedCell(
        plan_year=2026,
        document_sha256="1" * 64,
        page=None,
        unit_slug="produkt-11100",
        unit_level="Produkt",
        unit_key="11100",
        unit_name="Verwaltung",
        statement="result",
        part=1,
        row=18,
        item=None,
        label="Summe der Aufwendungen",
        column=4,
        column_kind="plan",
        fiscal_year=2026,
        printed=90,
        corrected=80,
        note="Druckfehler in Zeile 16 korrigiert.",
        note_en="Typo in line 16 corrected.",
        source_line=16,
    )
    summary = release_mod.PlanReleaseSummary(
        plan_year=2026,
        load_id=1,
        document_sha256="1" * 64,
        released=True,
        units=0,
        tables_released=0,
        held_back_tables=(),
        structure_mismatches=(),
        totals={},
        plan_year_totals=None,
        kind="budget_plan",
        refiled_tables=(line_refile,),
        amended_cells=(line_amend,),
    )
    loaded = release_mod._LoadedPlan(
        load_id=1,
        document_id=42,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.csv",
        sha256="1" * 64,
        pages=None,
        fetched_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        source_lines=50,
    )
    evaluated = release_mod._EvaluatedPlan(
        loaded=loaded,
        tree=empty_tree,
        published_unit_slugs=frozenset(),
        candidate_table_ids=(),
        summary=summary,
    )

    # 1. DB write path (_insert_published_plan) writes source_line for BOTH refile and amend.
    release_mod._insert_published_plan(
        _RecordingCursor(),  # type: ignore[arg-type]
        release_id=1,
        ars="010550028028",
        instance=instance,
        evaluated=evaluated,
    )
    corr_rows_inserted = next(
        rows for sql, rows in executed if "INSERT INTO published.haushalt_correction" in sql
    )
    by_kind = {row[4]: row for row in corr_rows_inserted}
    assert by_kind["amend"][11] is None
    assert by_kind["amend"][37] == 16
    assert by_kind["refile"][11] is None
    assert by_kind["refile"][37] == 22

    # 2. Snapshot construction carries source_line for BOTH refile and amend.
    snap_corrs = release_mod._correction_rows_from_summary(
        summary,
        whole_budget_levels=frozenset(("Gesamtbudget",)),
    )
    snap_by_kind = {c.kind: c for c in snap_corrs}
    assert snap_by_kind["amend"].page is None
    assert snap_by_kind["amend"].source_line == 16
    assert snap_by_kind["refile"].page is None
    assert snap_by_kind["refile"].source_line == 22


def test_low5_r3_document_source_lines_preserves_reading_file_line_count() -> None:
    """L2: _insert_published_plan writes loaded.source_lines (50) and falls back to MAX(source_line)."""
    from haushalt.structure import PlanTree
    from malenter.load import ensure_document

    def _make_cursor(max_line: int) -> tuple[Any, list[tuple[str, Any]]]:
        executed: list[tuple[str, Any]] = []

        class _RecordingCursor:
            def execute(self, sql: str, params: Any = ()) -> _RecordingCursor:
                executed.append((sql, params))
                return self

            def executemany(self, sql: str, seq: Any) -> _RecordingCursor:
                executed.append((sql, list(seq)))
                return self

            def fetchone(self) -> tuple[Any, ...] | None:
                sql = executed[-1][0]
                if "SELECT id" in sql:
                    return None
                if "INSERT INTO core.document" in sql:
                    return (42,)
                if "SELECT MAX(l.source_line)" in sql:
                    return (max_line,)
                return None

            def fetchall(self) -> list[tuple[Any, ...]]:
                return []

        return _RecordingCursor(), executed

    # 1. ensure_document persists source_lines=50 into core.document.
    cur_doc, executed_doc = _make_cursor(max_line=12)
    doc_id = ensure_document(
        cur_doc,
        source_id="src",
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.csv",
        filename="plan.csv",
        sha256="1" * 64,
        file_bytes=512,
        fetched_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        pages=None,
        source_lines=50,
        update_title=True,
    )
    assert doc_id == 42
    insert_sql, insert_params = next(
        (s, p) for s, p in executed_doc if "INSERT INTO core.document" in s
    )
    assert "source_lines" in insert_sql
    assert 50 in insert_params

    # 2. _insert_published_plan uses loaded.source_lines (50) directly without querying MAX(source_line).
    instance = InstanceConfig(
        root=Path(),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
        area=AreaConfig(ars="010550028028", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        framework=FrameworkConfig(key_levels=("Produktgruppe", "Produkt")),
    )
    empty_tree = PlanTree(
        units={},
        parent={},
        children={},
        top_level=(),
        root_slug=None,
        has_figures=frozenset(),
        leaves_by_unit={},
        leaves=(),
    )
    summary = release_mod.PlanReleaseSummary(
        plan_year=2026,
        load_id=1,
        document_sha256="1" * 64,
        released=True,
        units=0,
        tables_released=0,
        held_back_tables=(),
        structure_mismatches=(),
        totals={},
        plan_year_totals=None,
        kind="budget_plan",
    )
    loaded_with_count = release_mod._LoadedPlan(
        load_id=1,
        document_id=42,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.csv",
        sha256="1" * 64,
        pages=None,
        fetched_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        source_lines=50,
    )
    cur_rel, executed_rel = _make_cursor(max_line=12)
    release_mod._insert_published_plan(
        cur_rel,
        release_id=7,
        ars="010550028028",
        instance=instance,
        evaluated=release_mod._EvaluatedPlan(
            loaded=loaded_with_count,
            tree=empty_tree,
            published_unit_slugs=frozenset(),
            candidate_table_ids=(),
            summary=summary,
        ),
    )
    pub_doc_sql, pub_doc_params = next(
        (s, p) for s, p in executed_rel if "INSERT INTO published.haushalt_document" in s
    )
    assert "source_lines" in pub_doc_sql
    assert pub_doc_params[6] == 0  # pages = 0 for line-based document
    assert pub_doc_params[15] == 50  # loaded.source_lines, not MAX(source_line)=12
    assert not any("SELECT MAX(l.source_line)" in s for s, _ in executed_rel)

    # 3. When loaded.source_lines is None (legacy row), _insert_published_plan falls back to MAX(source_line).
    loaded_legacy = release_mod._LoadedPlan(
        load_id=1,
        document_id=42,
        area_id=1,
        plan_year=2026,
        kind="budget_plan",
        title="Plan 2026",
        official_url="https://example.invalid/plan.csv",
        sha256="1" * 64,
        pages=None,
        fetched_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
        source_lines=None,
    )
    cur_fb, executed_fb = _make_cursor(max_line=12)
    release_mod._insert_published_plan(
        cur_fb,
        release_id=7,
        ars="010550028028",
        instance=instance,
        evaluated=release_mod._EvaluatedPlan(
            loaded=loaded_legacy,
            tree=empty_tree,
            published_unit_slugs=frozenset(),
            candidate_table_ids=(),
            summary=summary,
        ),
    )
    assert any("SELECT MAX(l.source_line)" in s for s, _ in executed_fb)
    _, fb_params = next(
        (s, p) for s, p in executed_fb if "INSERT INTO published.haushalt_document" in s
    )
    assert fb_params[6] == 0
    assert fb_params[15] == 12


def test_low6_r3_two_year_document_title_is_stable_across_both_loads() -> None:
    """LOW-6 (r3): fallback title of a two-year document stays identical across both year loads."""
    from haushalt.load import resolve_document_title

    t26 = resolve_document_title(
        "",
        kind="budget_plan",
        year=2026,
        years=(2026, 2027),
        filename="doppelhaushalt.pdf",
    )
    t27 = resolve_document_title(
        "",
        kind="budget_plan",
        year=2027,
        years=(2026, 2027),
        filename="doppelhaushalt.pdf",
    )
    assert t26 == "Haushaltsplan 2026/2027"
    assert t27 == t26


def test_low6_r3_reconcile_tax_overviews_merges_corrections_from_second_plan_year() -> None:
    """LOW-6 (r3): column and cell corrections anchored to the second year of a two-year document still apply once."""
    from haushalt.instance import TaxOverviewCell, TaxOverviewColumn
    from haushalt.tax_overview import (
        AccountsSingleAccount,
        LoadedTaxOverviewAmount,
        LoadedTaxOverviewTable,
        reconcile_tax_overviews,
    )

    shared_sha = "c" * 64
    amounts = (
        LoadedTaxOverviewAmount(
            position=1,
            line_code="grundsteuer_b",
            section="revenues",
            is_total=False,
            label="Grundsteuer B",
            column_pos=1,
            fiscal_year=2023,
            printed_kind=None,
            raw_kind="Ergebinis",
            footnote_marks=(),
            amount_eur=1_500_000,
        ),
    )
    tables = [
        LoadedTaxOverviewTable(
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=shared_sha,
            document_title="Doppelhaushalt 2026/2027",
            page=12,
            unit_eur=1000,
            check_status="incomplete",
            check_notes="unknown column head 'Ergebinis' for year 2023",
            footnotes={},
            amounts=amounts,
        ),
        LoadedTaxOverviewTable(
            source_kind="budget_plan",
            source_plan_year=2027,
            source_supplement=None,
            document_sha256=shared_sha,
            document_title="Doppelhaushalt 2026/2027",
            page=12,
            unit_eur=1000,
            check_status="incomplete",
            check_notes="unknown column head 'Ergebinis' for year 2023",
            footnotes={},
            amounts=amounts,
        ),
    ]
    accounts_by_year = {
        2023: {
            "4012000": AccountsSingleAccount(
                fiscal_year=2023,
                item_no="4012000",
                amount_cents=1_600_000_00,
                document_sha256="b" * 64,
                page=5,
            )
        }
    }
    col_corr = TaxOverviewColumn(
        plan_year=2027,
        supplement=None,
        page=12,
        fiscal_year=2023,
        printed_head="Ergebinis",
        corrected_kind="result",
        reason="Typo in printed column header.",
        note="Druckfehler in der Spaltenüberschrift.",
        note_en="Typo in column header.",
    )
    cell_corr = TaxOverviewCell(
        plan_year=2027,
        supplement=None,
        page=12,
        fiscal_year=2023,
        line_code="grundsteuer_b",
        printed_eur=1_500_000,
        accounts_eur=1_600_000,
        reason="Annual accounts report 1,600,000 EUR.",
        note="Abweichung zum Jahresabschluss.",
        note_en="Differs from annual accounts.",
    )
    rec = reconcile_tax_overviews(
        tables,
        accounts_by_year=accounts_by_year,
        column_corrections=(col_corr,),
        cell_corrections=(cell_corr,),
        ars="010550028028",
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert not rec.skipped_tables
    assert not rec.unapplied_corrections
    assert len(rec.accounts_diffs) == 1
    assert [c.kind for c in rec.corrections] == ["accounts_override", "column_head"]


def test_low7_r3_load_reading_rejects_unknown_parser_without_version(tmp_path: Path) -> None:
    """LOW-7 (r3): load_reading refuses an unknown parser name instead of falling back to budget_pdf."""
    from haushalt.instance import SourceConfig, StateDocument
    from haushalt.load import load_reading

    instance = _make_instance(tmp_path)
    source = SourceConfig(
        id="budget_documents",
        title="Budget",
        publisher="Musterstadt",
        address="https://example.invalid/budget",
        licence="CC-BY-4.0",
        terms="",
        toml_path=tmp_path / "budget_documents.toml",
        state_path=tmp_path / "budget_documents.state.json",
        documents=(
            StateDocument(
                url="https://example.invalid/Haushaltsplan_2026.pdf",
                title="Haushaltsplan 2026",
                kind="budget_plan",
                year=2026,
                bytes=2000,
            ),
        ),
    )
    reading = Reading(
        tables=[
            Table(
                statement="result",
                year=2026,
                unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
                parents=[],
                columns=[Column(1, "plan", 2026)],
                source_lines=[2],
                form_free=True,
                items=[
                    Item(
                        "4012000",
                        None,
                        source_line=2,
                        words=["Grundsteuer B"],
                        amounts={1: 100},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 100},
            )
        ],
        source_lines=2,
    )

    class _FailIfTouchedConn:
        def transaction(self) -> Any:
            raise AssertionError("database must not be touched for unknown parser")

    with pytest.raises(LoadError, match="unknown_reader"):
        load_reading(
            _FailIfTouchedConn(),  # type: ignore[arg-type]
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="1" * 64,
            file_bytes=2000,
            fetched_at="2026-12-26T10:00:00Z",
            parser="unknown_reader",
            parser_version=None,
        )


def test_rv3_low3_budget_load_passes_haushalt_dataset_id_to_ensure_document(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RV3 LOW-3: haushalt.load.load_reading passes dataset_id='haushalt' to ensure_document."""
    from contextlib import contextmanager

    from haushalt import load as haushalt_load
    from haushalt.instance import SourceConfig, StateDocument
    from haushalt.load import load_reading
    from malenter.reading import Column, Reading, Row, Table, Unit

    instance = _make_instance(tmp_path)
    source = SourceConfig(
        id="budget_documents",
        title="Budget",
        publisher="Musterstadt",
        address="https://example.invalid/budget",
        licence="CC-BY-4.0",
        terms="",
        toml_path=tmp_path / "budget_documents.toml",
        state_path=tmp_path / "budget_documents.state.json",
        documents=(
            StateDocument(
                url="https://example.invalid/Haushaltsplan_2026.pdf",
                title="Haushaltsplan 2026",
                kind="budget_plan",
                year=2026,
                bytes=2000,
            ),
        ),
    )
    amounts = {1: 500, 10: 500, 11: 400, 18: 400, 19: 100, 23: 100, 26: 100}
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Gesamtbudget", None, None, "Gesamt"),
        parents=[],
        pages=[1],
        columns=[Column(6, "plan", 2026)],
        rows={
            rno: Row(number=rno, page=1, words=[f"Row {rno}"], amounts={6: amounts.get(rno, 0)})
            for rno in range(1, 27)
        },
    )
    reading = Reading(tables=[table], pages=10)

    captured: dict[str, Any] = {}

    class _StopAfterDoc(RuntimeError):
        pass

    def _capture_ensure_document(_cur: Any, **kwargs: Any) -> int:
        captured.update(kwargs)
        raise _StopAfterDoc

    monkeypatch.setattr(haushalt_load, "ensure_area", lambda _cur, _area: 1)
    monkeypatch.setattr(haushalt_load, "ensure_source", lambda _cur, _src: "budget_documents")
    monkeypatch.setattr(haushalt_load, "ensure_document", _capture_ensure_document)

    class _StubConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        @contextmanager
        def cursor(self) -> Any:
            yield object()

    with pytest.raises(_StopAfterDoc):
        load_reading(
            _StubConn(),  # type: ignore[arg-type]
            reading,
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="1" * 64,
            file_bytes=2000,
            fetched_at="2026-12-26T10:00:00Z",
            parser="budget_pdf",
            parser_version="0.2.0",
        )
    assert captured.get("dataset_id") == "haushalt"
