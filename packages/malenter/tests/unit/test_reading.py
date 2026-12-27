"""Unit tests for the core neutral reading format and statement checks."""

from __future__ import annotations

import pytest

from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter._sandbox_codec import dumps_typed, loads_typed
from malenter.reading import (
    OVERALL_UNIT,
    Column,
    Item,
    Reading,
    Row,
    SubRow,
    Table,
    TaxOverviewTable,
    Unit,
    validate_evidence,
)
from malenter.statement_checks import check

pytestmark = pytest.mark.unit


def test_evidence_invariant_requires_exactly_one_of_page_or_source_line() -> None:
    """Every Row, Item and SubRow must carry page OR source_line, never both or neither."""
    # Valid page evidence
    r_page = Row(1, page=5, words=["Steuern"], amounts={4: 100})
    assert r_page.page == 5
    assert r_page.source_line is None

    # Valid source_line evidence
    r_line = Row(1, source_line=12, words=["Steuern"], amounts={4: 100})
    assert r_line.page is None
    assert r_line.source_line == 12

    # Neither set -> error
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        Row(1, words=["Steuern"])
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        Item("4012000", 1)
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        SubRow("35a")

    # Both set -> error
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        Row(1, page=1, source_line=2)
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        Item("4012000", 1, page=1, source_line=2)
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        SubRow("35a", page=1, source_line=2)

    # Zero or negative -> error
    with pytest.raises(ValueError, match="positive integer"):
        validate_evidence(0, None)
    with pytest.raises(ValueError, match="positive integer"):
        validate_evidence(None, 0)
    with pytest.raises(ValueError, match="positive integer"):
        validate_evidence(True, None)
    with pytest.raises(ValueError, match="positive integer"):
        TaxOverviewTable(page=0, unit_eur=1000, columns=[])


def test_item_validates_item_kind_and_populates_account_or_product() -> None:
    """Item validates item_kind consistency and fills account/product from number when omitted."""
    acc = Item("4012000", None, source_line=3, item_kind="account", amounts={1: 500})
    assert acc.item_kind == "account"
    assert acc.account == "4012000"
    assert acc.product is None

    # Form-free item may carry both account and product
    flat = Item(
        "4012000",
        None,
        source_line=4,
        item_kind="account",
        account="4012000",
        product="11120",
        amounts={1: 500},
    )
    assert flat.account == "4012000"
    assert flat.product == "11120"

    prod = Item("11120", 1, page=10, item_kind="product", amounts={4: 100})
    assert prod.product == "11120"
    assert prod.account is None

    with pytest.raises(ValueError, match="unsupported item_kind"):
        Item("4012000", 1, page=1, item_kind="unknown")
    with pytest.raises(ValueError, match="product item cannot also set account"):
        Item("11120", 1, page=1, item_kind="product", account="4012000")
    with pytest.raises(ValueError, match="subrow item cannot set account or product"):
        Item("35a", 35, page=1, item_kind="subrow", account="4012000")


def test_form_free_check_verifies_printed_totals_and_never_returns_exact() -> None:
    """Form-free tables check the sums they can prove, return sums_only/unchecked, never exact."""
    unit = Unit("Produkt", "11120", "1.1.1.20", "Hauptamt")
    cols = [Column(1, "plan", 2026)]
    items = [
        Item(
            "4012000",
            None,
            source_line=2,
            words=["Grundsteuer B"],
            amounts={1: 1000},
            item_kind="account",
            account="4012000",
            product="11120",
        ),
        Item(
            "4013000",
            None,
            source_line=3,
            words=["Gewerbesteuer"],
            amounts={1: 2500},
            item_kind="account",
            account="4013000",
            product="11120",
        ),
    ]

    # 1. With matching printed total -> sums_only (never exact!)
    tbl_checked = Table(
        statement="result",
        year=2026,
        unit=unit,
        parents=[],
        columns=cols,
        source_lines=[2, 3],
        form_free=True,
        items=items,
        printed_totals={1: 3500},
    )
    verdict = check(tbl_checked)
    assert verdict.status == "sums_only"
    assert verdict.findings == []
    assert verdict.missing == []

    # 2. Without printed totals -> unchecked (never exact!)
    tbl_unchecked = Table(
        statement="result",
        year=2026,
        unit=unit,
        parents=[],
        columns=cols,
        source_lines=[2, 3],
        form_free=True,
        items=items,
    )
    verdict_u = check(tbl_unchecked)
    assert verdict_u.status == "unchecked"
    assert verdict_u.findings == []

    # 3. With wrong printed total -> failed
    tbl_failed = Table(
        statement="result",
        year=2026,
        unit=unit,
        parents=[],
        columns=cols,
        source_lines=[2, 3],
        form_free=True,
        items=items,
        printed_totals={1: 9999},
    )
    verdict_f = check(tbl_failed)
    assert verdict_f.status == "failed"
    assert len(verdict_f.findings) == 1
    assert verdict_f.findings[0].printed == 9999
    assert verdict_f.findings[0].computed == 3500

    # 4. With reader problems or empty items -> incomplete
    tbl_empty = Table(
        statement="result",
        year=2026,
        unit=unit,
        parents=[],
        columns=cols,
        form_free=True,
        items=[],
    )
    assert check(tbl_empty).status == "incomplete"

    tbl_prob = Table(
        statement="result",
        year=2026,
        unit=unit,
        parents=[],
        columns=cols,
        source_lines=[2, 3],
        form_free=True,
        items=items,
        problems=["line 2: unparseable amount"],
    )
    assert check(tbl_prob).status == "incomplete"


def test_reading_roundtrips_through_sandbox_codec_with_line_evidence_and_two_years() -> None:
    """Core Reading round-trips strictly through malenter._sandbox_codec for PDF and CSV readings."""
    unit = Unit("Produkt", "11120", "1.1.1.20", "Hauptamt")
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
                        amounts={1: 1200},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 1200},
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
                        amounts={1: 1300},
                        item_kind="account",
                        account="4012000",
                        product="11120",
                    )
                ],
                printed_totals={1: 1300},
            ),
        ],
        source_lines=3,
    )
    encoded = dumps_typed(reading)
    decoded = loads_typed(encoded, Reading)
    assert decoded == reading
    assert decoded.years == (2026, 2027)
    assert decoded.year is None
    assert decoded.tables[0].unit == unit
    assert Unit("", None, None, "") == OVERALL_UNIT
    # Verify StateProfile satisfies StatementFormProfile structurally.
    assert check(decoded.tables[0], profile=SCHLESWIG_HOLSTEIN).status == "sums_only"


def test_low5_form_free_partial_printed_totals_names_unproven_columns() -> None:
    """LOW-5: a form-free table with only some printed totals names unproven columns in verdict.notes."""
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
        parents=[],
        columns=[
            Column(1, "plan", 2025),
            Column(2, "plan", 2026),
            Column(3, "plan", 2027),
        ],
        source_lines=[2, 3],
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
            ),
            Item(
                "4013000",
                None,
                source_line=3,
                words=["Gewerbesteuer"],
                amounts={1: 200, 2: 240, 3: 260},
                item_kind="account",
                account="4013000",
                product="11120",
            ),
        ],
        printed_totals={1: 300},
    )
    verdict = check(table)
    assert verdict.status == "sums_only"
    joined = "; ".join(verdict.notes)
    assert "unproven" in joined.lower()
    assert "2" in joined
    assert "3" in joined
    assert "1" not in joined


def test_low5_form_free_rounding_diff_reports_rounding_note() -> None:
    """LOW-5: a form-free table matching within rounding tolerance reports rounding in verdict.notes."""
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
        parents=[],
        columns=[Column(1, "plan", 2026)],
        source_lines=[2, 3],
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
            ),
            Item(
                "4013000",
                None,
                source_line=3,
                words=["Gewerbesteuer"],
                amounts={1: 200},
                item_kind="account",
                account="4013000",
                product="11120",
            ),
        ],
        printed_totals={1: 301},
    )
    verdict = check(table)
    assert verdict.status == "sums_only"
    assert len(verdict.findings) == 1
    assert verdict.findings[0].rounding
    joined = "; ".join(verdict.notes)
    assert "rounding" in joined.lower()
    assert "1" in joined


def test_low4_r3_form_free_undeclared_item_column_is_incomplete() -> None:
    """LOW-4 (r3): an item amount in an undeclared column makes a form-free table incomplete."""
    table = Table(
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
                amounts={1: 100, 9: 999},
                item_kind="account",
                account="4012000",
                product="11120",
            )
        ],
        printed_totals={1: 100},
    )
    verdict = check(table)
    assert verdict.status == "incomplete"
    assert any("9" in m for m in verdict.missing)


def test_low4_r3_form_free_table_with_model_rows_is_incomplete() -> None:
    """LOW-4 (r3): model-form rows on a form-free table are not silently ignored."""
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
        parents=[],
        columns=[Column(1, "plan", 2026)],
        rows={1: Row(1, source_line=1, words=["Steuern"], amounts={1: 100})},
        source_lines=[1, 2],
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
    verdict = check(table)
    assert verdict.status == "incomplete"
    assert any("row" in m.lower() for m in verdict.missing)


def test_low4_r3_form_free_unknown_column_kind_is_incomplete_in_check() -> None:
    """LOW-4 (r3): check() itself returns incomplete for an unknown column kind on a form-free table."""
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11120", "1.1.1.20", "Steuern"),
        parents=[],
        columns=[Column(1, None, 2026)],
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
    verdict = check(table)
    assert verdict.status == "incomplete"
    assert any("kind" in m.lower() and "1" in m for m in verdict.missing)


def test_low7_r3_table_has_no_pdf_parser_state_fields() -> None:
    """LOW-7 (r3): core Table carries no PDF-parser-internal state fields (last, row)."""
    import dataclasses

    field_names = {f.name for f in dataclasses.fields(Table)}
    assert "last" not in field_names
    assert "row" not in field_names


def test_schedule_reading_validation_and_sandbox_codec_roundtrip() -> None:
    """ScheduleReading validates invariants and round-trips strictly through _sandbox_codec."""
    from decimal import Decimal

    from malenter.schedule_reading import (
        ScheduleCheck,
        ScheduleReading,
        ScheduleRow,
        ScheduleTable,
        ScheduleUnreadable,
    )

    reading = ScheduleReading(
        tables=(
            ScheduleTable(
                schedule="loans_nr2",
                legal_reference="§ 6 Abs. 1 Nr. 2 GemHVO-Doppik SH",
                title="Übersicht über die Entwicklung der Verbindlichkeiten aus Krediten",
                unit_eur=1000,
                pages=(14,),
                check_status="exact",
                rows=(
                    ScheduleRow(
                        schedule="loans_nr2",
                        row_key="year_2025",
                        printed_label="Soll - 2025",
                        row_order=1,
                        column_meaning="closing_stock",
                        amount=Decimal("12345000"),
                        unit="EUR",
                        basis="plan",
                        fiscal_year=2025,
                        as_of_date="2025-12-31",
                        page=14,
                    ),
                ),
                checks=(
                    ScheduleCheck(
                        schedule="loans_nr2",
                        check_kind="rollforward",
                        subject="year_2025",
                        printed_value=Decimal("12345000"),
                        computed_value=Decimal("12345000"),
                        tolerance=Decimal("1000"),
                        status="exact",
                        fiscal_year=2025,
                        page=14,
                    ),
                ),
            ),
        ),
        unreadable=(
            ScheduleUnreadable(
                schedule="ve_maturities",
                page=71,
                reason="Page without extractable text layer (scan).",
            ),
        ),
        pages=80,
    )
    encoded = dumps_typed(reading)
    decoded = loads_typed(encoded, ScheduleReading)
    assert decoded == reading

    # Also round-trips when embedded inside Reading
    full_reading = Reading(
        tables=[],
        schedules=list(reading.tables),
        schedules_unreadable=list(reading.unreadable),
    )
    assert loads_typed(dumps_typed(full_reading), Reading) == full_reading

    # Invalid column_meaning / basis / unit / status / evidence rejected
    with pytest.raises(ValueError, match="column_meaning"):
        ScheduleRow(
            schedule="loans_nr2",
            row_key="r",
            printed_label="L",
            row_order=1,
            column_meaning="bogus",
            amount=Decimal("10"),
            page=1,
        )
    with pytest.raises(ValueError, match="basis"):
        ScheduleRow(
            schedule="loans_nr2",
            row_key="r",
            printed_label="L",
            row_order=1,
            column_meaning="closing_stock",
            amount=Decimal("10"),
            basis="bogus",
            page=1,
        )
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        ScheduleRow(
            schedule="loans_nr2",
            row_key="r",
            printed_label="L",
            row_order=1,
            column_meaning="closing_stock",
            amount=Decimal("10"),
        )
    with pytest.raises(ValueError, match="status"):
        ScheduleCheck(
            schedule="loans_nr2",
            check_kind="rollforward",
            subject="r",
            printed_value=Decimal("1"),
            computed_value=Decimal("1"),
            tolerance=Decimal("0"),
            status="bogus",
            page=1,
        )
    with pytest.raises(ValueError, match="exactly one of page or source_line"):
        ScheduleUnreadable(
            schedule="ve_maturities",
            reason="unreadable",
        )
