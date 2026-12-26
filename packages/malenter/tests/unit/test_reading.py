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
    Unit,
    classify_item_no,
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


def test_classify_item_no_covers_accounts_products_subrows_and_refuses_unknown() -> None:
    """classify_item_no decides accounts, products, and sub-rows, and raises on undecidable values."""
    assert classify_item_no("4012000") == ("account", "4012000", None)
    assert classify_item_no("6927000") == ("account", "6927000", None)
    assert classify_item_no("11120") == ("product", None, "11120")
    assert classify_item_no("61100") == ("product", None, "61100")
    assert classify_item_no("35a") == ("subrow", None, None)
    assert classify_item_no("35e") == ("subrow", None, None)

    for bad in ("", "1234", "123456", "12345678", "abc", "35z"):
        with pytest.raises(ValueError, match="Cannot decide item_kind"):
            classify_item_no(bad)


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
