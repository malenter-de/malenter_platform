"""Unit tests for slug assignment and reading-to-row mapping without a database."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest

from budget_pdf.export import amount_lines
from haushalt.load import (
    LoadError,
    assign_slugs,
    map_reading,
    parse_fetched_at,
    unit_base_slug,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.forms import RULES
from malenter.reading import Column, Item, Reading, Row, SubRow, Table, Unit

pytestmark = pytest.mark.unit

SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _columns(statement: str, year: int = 2026) -> list[Column]:
    if statement == "result":
        return [
            Column(4, "result", year - 2, 274.0),
            Column(5, "plan", year - 1, 327.0),
            Column(6, "plan", year, 380.0),
        ]
    return [
        Column(4, "result", year - 2, 222.0),
        Column(5, "plan", year, 275.0),
        Column(6, "commitment", None, 328.0),
    ]


def _exact_rows(statement: str, columns: list[Column], *, page: int = 1) -> dict[int, Row]:
    rules = [r for r in RULES[statement] if not r.optional]
    last = max(r.total for r in rules)
    total_nos = {r.total for r in rules}
    rows: dict[int, Row] = {}
    for num in range(1, last + 1):
        if num not in total_nos:
            rows[num] = Row(
                number=num,
                page=page,
                groups=["40"] if num == 1 else [],
                words=[f"Row {num}"],
                amounts={col.number: num * 100 + col.number for col in columns},
            )
    for rule in rules:
        rows[rule.total] = Row(
            number=rule.total,
            page=page,
            groups=[],
            words=[f"Total {rule.total}"],
            amounts={
                col.number: sum(rows[n].amounts[col.number] for n in rule.plus)
                - sum(rows[n].amounts[col.number] for n in rule.minus)
                for col in columns
            },
        )
    return dict(sorted(rows.items()))


def test_slug_rule_plain_and_with_punctuation() -> None:
    plain = Unit("Produktbudget", "120101", "1.1.1.20", "Haupt- und Personalamt")
    punct = Unit("Sachbereichs- / Sonderbudget", "12", None, "Hauptamt")
    no_key = Unit("Gesamtbudget", None, None, "Gesamthaushalt")

    assert unit_base_slug(plain) == "produktbudget-120101"
    assert unit_base_slug(punct) == "sachbereichs-sonderbudget-12"
    assert unit_base_slug(no_key) == "gesamtbudget"

    for slug in (unit_base_slug(plain), unit_base_slug(punct), unit_base_slug(no_key)):
        assert SLUG_PATTERN.fullmatch(slug)


def test_slug_disambiguates_two_units_sharing_level_and_key_by_parent_key() -> None:
    parent_a = Unit("Budgetgruppe", "1203", None, "Bauen")
    parent_b = Unit("Budgetgruppe", "1204", None, "Schulen")
    shared = Unit("Produktgruppe", "551", None, "Gruenflaechen")

    paths = [
        (parent_a,),
        (parent_a, shared),
        (parent_b,),
        (parent_b, shared),
    ]
    slugs = assign_slugs(paths)

    assert slugs[(parent_a,)] == "budgetgruppe-1203"
    assert slugs[(parent_b,)] == "budgetgruppe-1204"
    assert slugs[(parent_a, shared)] == "1203-produktgruppe-551"
    assert slugs[(parent_b, shared)] == "1204-produktgruppe-551"
    assert len(set(slugs.values())) == len(paths)
    assert all(SLUG_PATTERN.fullmatch(s) for s in slugs.values())


def test_slug_disambiguates_deeper_collisions_and_same_level_top_units() -> None:
    gp1 = Unit("Sachgebietsbudget", "10", None, "Amt A")
    gp2 = Unit("Sachgebietsbudget", "20", None, "Amt B")
    mid = Unit("Budgetgruppe", "100", None, "Gruppe")
    leaf = Unit("Produktgruppe", "551", None, "Produkt")

    deep_paths = [
        (gp1,),
        (gp1, mid),
        (gp1, mid, leaf),
        (gp2,),
        (gp2, mid),
        (gp2, mid, leaf),
    ]
    deep_slugs = assign_slugs(deep_paths)
    assert deep_slugs[(gp1, mid)] == "10-budgetgruppe-100"
    assert deep_slugs[(gp2, mid)] == "20-budgetgruppe-100"
    assert deep_slugs[(gp1, mid, leaf)] == "10-100-produktgruppe-551"
    assert deep_slugs[(gp2, mid, leaf)] == "20-100-produktgruppe-551"

    top_a = Unit("Produktbudget", "500", "1.1.1", "Alpha")
    top_b = Unit("Produktbudget", "500", "1.1.2", "Beta")
    top_slugs = assign_slugs([(top_a,), (top_b,)])
    assert len(set(top_slugs.values())) == 2
    assert all(SLUG_PATTERN.fullmatch(s) for s in top_slugs.values())


def test_map_reading_builds_units_parts_statuses_lines_and_amounts() -> None:
    parent_a = Unit("Budgetgruppe", "1203", None, "Bauen")
    parent_b = Unit("Budgetgruppe", "1204", None, "Schulen")
    shared_a = Unit("Produktgruppe", "551", "5.5.1", "Gruen A")
    shared_b = Unit("Produktgruppe", "551", "5.5.1", "Gruen B")

    res_cols = _columns("result")
    fin_cols = _columns("financial")

    # Table 1 (page 5): detailed result table for shared_a (intentionally placed before page 2
    # summary table so we prove `part` is assigned in page order).
    detailed_rows = _exact_rows("result", res_cols, page=5)
    detailed_rows[1].items = [
        Item(
            number="4012000",
            row=1,
            page=5,
            groups=["40"],
            words=["Grundsteuer", "B"],
            amounts={4: 60, 5: 60, 6: 60},
        ),
        Item(
            number="4013000",
            row=1,
            page=5,
            groups=["40"],
            words=["Gewerbesteuer"],
            amounts={4: 44, 5: 45, 6: 46},
        ),
    ]
    extra_item = Item(
        number="3161000",
        row=26,
        page=6,
        groups=[],
        words=["Kreditaufnahme"],
        amounts={6: 5000},
    )
    table_detailed = Table(
        statement="result",
        year=2026,
        unit=shared_a,
        parents=[parent_a],
        columns=res_cols,
        rows=detailed_rows,
        pages=[5, 6],
        extra=[extra_item],
    )

    # Table 2 (page 2): summary result table for the same unit -> must get part=1, detailed gets part=2.
    table_summary = Table(
        statement="result",
        year=2026,
        unit=shared_a,
        parents=[parent_a],
        columns=res_cols,
        rows=_exact_rows("result", res_cols, page=2),
        pages=[2],
    )

    # Table 3 (page 8): incomplete financial table for shared_b (missing total row 36).
    incomplete_rows = _exact_rows("financial", fin_cols, page=8)
    del incomplete_rows[36]
    table_incomplete = Table(
        statement="financial",
        year=2026,
        unit=shared_b,
        parents=[parent_b],
        columns=fin_cols,
        rows=incomplete_rows,
        pages=[8],
        problems=["page 8: synthetic problem"],
    )

    # Table 4 (page 9): failed result table (wrong total in row 10).
    failed_rows = _exact_rows("result", res_cols, page=9)
    failed_rows[10].amounts[6] += 999
    table_failed = Table(
        statement="result",
        year=2026,
        unit=shared_b,
        parents=[parent_b],
        columns=res_cols,
        rows=failed_rows,
        pages=[9],
    )

    reading = Reading(
        tables=[table_detailed, table_summary, table_incomplete, table_failed],
        pages=9,
    )
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)

    # Units: parent_a (parent-only), shared_a, parent_b (parent-only), shared_b.
    assert len(mapped.units) == 4
    by_slug = {u.slug: (idx, u) for idx, u in enumerate(mapped.units)}
    assert set(by_slug) == {
        "budgetgruppe-1203",
        "1203-produktgruppe-551",
        "budgetgruppe-1204",
        "1204-produktgruppe-551",
    }
    assert by_slug["budgetgruppe-1203"][1].parent_index is None
    assert by_slug["1203-produktgruppe-551"][1].parent_index == by_slug["budgetgruppe-1203"][0]
    assert by_slug["budgetgruppe-1204"][1].parent_index is None
    assert by_slug["1204-produktgruppe-551"][1].parent_index == by_slug["budgetgruppe-1204"][0]

    # Tables: part ordering, detailed flag, statuses, notes.
    assert len(mapped.tables) == 4
    mt_detailed, mt_summary, mt_incomplete, mt_failed = mapped.tables
    assert mt_summary.part == 1
    assert mt_detailed.part == 2
    assert mt_detailed.detailed is True
    assert mt_summary.detailed is False
    assert mt_detailed.check_status == "exact"
    assert mt_detailed.check_notes is None
    assert mt_summary.check_status == "exact"
    assert mt_incomplete.check_status == "incomplete"
    assert mt_incomplete.check_notes is not None
    assert "synthetic problem" in mt_incomplete.check_notes
    assert "row 36" in mt_incomplete.check_notes
    assert mt_failed.check_status == "failed"
    assert mt_failed.check_notes is not None
    assert "row 10 column 6" in mt_failed.check_notes
    assert mapped.status_counts == {
        "exact": 2,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 1,
        "incomplete": 1,
    }

    # Detailed table lines: row 1 followed by its 2 breakdown items, then rows 2..26, then extra item.
    result_totals = SCHLESWIG_HOLSTEIN.totals("result")
    assert mt_detailed.lines[0].row_no == 1
    assert mt_detailed.lines[0].item_no is None
    assert mt_detailed.lines[0].breakdown is None
    assert mt_detailed.lines[0].is_total is False
    assert mt_detailed.lines[1].item_no == "4012000"
    assert mt_detailed.lines[1].breakdown is True
    assert mt_detailed.lines[1].is_total is False
    assert mt_detailed.lines[2].item_no == "4013000"
    assert mt_detailed.lines[2].breakdown is True
    assert mt_detailed.lines[-1].row_no == 26
    assert mt_detailed.lines[-1].item_no == "3161000"
    assert mt_detailed.lines[-1].breakdown is False
    assert mt_detailed.lines[-1].is_total is False
    for line in mt_detailed.lines:
        if line.item_no is None:
            assert line.is_total is (line.row_no in result_totals)
            assert line.breakdown is None
        else:
            assert line.is_total is False

    # Nothing lost or invented: compare every amount against budget_pdf.export.amount_lines.
    expected_amounts: list[tuple[int, int, str, str, int, str, int | None, int]] = []
    for idx, table in enumerate(reading.tables, start=1):
        for entry in amount_lines(idx, table):
            expected_amounts.append(
                (
                    int(str(entry["table"])),
                    int(str(entry["row"])),
                    str(entry["item"]),
                    str(entry["breakdown"]),
                    int(str(entry["column"])),
                    str(entry["kind"]),
                    None if entry["year"] == "" else int(str(entry["year"])),
                    int(str(entry["amount"])),
                )
            )

    actual_amounts: list[tuple[int, int, str, str, int, str, int | None, int]] = []
    for idx, mtable in enumerate(mapped.tables, start=1):
        assert [line.position for line in mtable.lines] == list(range(1, len(mtable.lines) + 1))
        for line in mtable.lines:
            bd = "" if line.breakdown is None else ("yes" if line.breakdown else "no")
            for amt in line.amounts:
                actual_amounts.append(
                    (
                        idx,
                        line.row_no,
                        line.item_no or "",
                        bd,
                        amt.column_no,
                        amt.kind,
                        amt.fiscal_year,
                        amt.amount_eur,
                    )
                )

    assert actual_amounts == expected_amounts
    assert mapped.amount_count == len(expected_amounts)


def test_map_reading_marks_table_incomplete_when_column_kind_is_unknown() -> None:
    good_cols = _columns("result")
    good_table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produktbudget", "120101", None, "Verwaltung"),
        parents=[],
        columns=good_cols,
        rows=_exact_rows("result", good_cols, page=1),
        pages=[1],
    )
    unknown_cols = [
        Column(4, None, 2026, 274.0),
        Column(6, "plan", 2026, 380.0),
    ]
    bad_table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produktbudget", "120102", None, "Bauhof"),
        parents=[],
        columns=unknown_cols,
        rows={1: Row(number=1, page=2, words=["Steuern"], amounts={4: 100, 6: 250})},
        pages=[2],
    )

    mapped = map_reading(
        Reading(tables=[good_table, bad_table], pages=2), profile=SCHLESWIG_HOLSTEIN
    )
    assert len(mapped.tables) == 2
    assert mapped.tables[0].check_status == "exact"
    assert mapped.tables[1].check_status == "incomplete"
    assert mapped.tables[1].check_notes is not None
    assert "column 4" in mapped.tables[1].check_notes
    assert "unknown kind" in mapped.tables[1].check_notes
    assert len(mapped.tables[1].lines) == 1
    assert [(a.column_no, a.kind, a.amount_eur) for a in mapped.tables[1].lines[0].amounts] == [
        (6, "plan", 250)
    ]

    # A non-None unsupported string kind is still a hard mapping error.
    bogus_table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produktbudget", "120103", None, "Bogus"),
        parents=[],
        columns=[Column(4, "bogus", 2026, 274.0)],
        rows={1: Row(number=1, page=3, words=["Steuern"], amounts={4: 100})},
        pages=[3],
    )
    with pytest.raises(LoadError, match="unsupported kind"):
        map_reading(Reading(tables=[bogus_table], pages=1), profile=SCHLESWIG_HOLSTEIN)


def test_map_reading_keeps_the_readers_notes_without_changing_the_status() -> None:
    cols = _columns("financial")
    table = Table(
        statement="financial",
        year=2021,
        unit=Unit("Produktgruppe", "612", None, "Sonstige allgemeine Finanzwirtschaft"),
        parents=[],
        columns=cols,
        rows=_exact_rows("financial", cols, page=305),
        pages=[305],
        notes=["page 305: row 39 printed as 38"],
    )

    [mapped] = map_reading(Reading(tables=[table], pages=1), profile=SCHLESWIG_HOLSTEIN).tables

    assert mapped.check_status == "exact"
    assert mapped.check_notes == "page 305: row 39 printed as 38"


def test_parse_fetched_at_handles_dates_timestamps_and_rejects_invalid() -> None:
    assert parse_fetched_at("2026-12-16") == datetime(2026, 12, 16, 0, 0, tzinfo=UTC)
    assert parse_fetched_at(date(2026, 12, 16)) == datetime(2026, 12, 16, 0, 0, tzinfo=UTC)
    assert parse_fetched_at("2026-12-16T21:47:24Z") == datetime(
        2026, 12, 16, 21, 47, 24, tzinfo=UTC
    )
    assert parse_fetched_at("2026-12-16T10:00:00") == datetime(2026, 12, 16, 10, 0, 0, tzinfo=UTC)

    with pytest.raises(LoadError, match="fetched_at"):
        parse_fetched_at("not-a-date")


def test_ensure_source_upserts_declared_title_and_publisher_without_invention() -> None:
    from pathlib import Path
    from typing import Any

    from haushalt.instance import SourceConfig
    from malenter.load import ensure_source

    executed: list[tuple[str, tuple[Any, ...]]] = []

    class _FakeCursor:
        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
            executed.append((" ".join(query.split()), params))
            return self

        def fetchone(self) -> Any:
            return None

    source = SourceConfig(
        id="town_budget_documents",
        title="Official budget documents",
        publisher="Municipality of Town",
        address="https://example.invalid/budget",
        licence="CC-BY-4.0",
        terms="Checked 2026-12-17",
        documents=(),
        toml_path=Path("sources/budget_documents.toml"),
        state_path=Path("sources/budget_documents.state.json"),
    )
    cur: Any = _FakeCursor()
    source_id = ensure_source(cur, source)

    assert source_id == "town_budget_documents"
    assert len(executed) == 1
    sql_text, params = executed[0]
    assert "INSERT INTO core.source" in sql_text
    assert "ON CONFLICT (id) DO UPDATE" in sql_text
    assert params == (
        "town_budget_documents",
        "Official budget documents",
        "Municipality of Town",
        "https://example.invalid/budget",
        "CC-BY-4.0",
        "Checked 2026-12-17",
    )


def test_read_pdf_accepts_supplementary_budget_and_refuses_mixed_supplements(
    tmp_path, monkeypatch
) -> None:
    """A supplementary budget with one consistent supplement number is accepted; mixed numbers are refused."""
    from haushalt import load

    pdf = tmp_path / "nachtrag.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    t1 = Table(statement="result", year=2026, unit=Unit("", None, None, ""), parents=[], columns=[])
    t1.supplement = 1
    reading = Reading(pages=2)
    reading.tables.append(t1)
    monkeypatch.setattr(load, "run_reader_in_sandbox", lambda *_a, **_kw: reading)

    out_reading, digest, file_bytes = load.read_pdf(pdf, profile=SCHLESWIG_HOLSTEIN)
    assert out_reading is reading
    assert len(digest) == 64
    assert file_bytes == len(b"%PDF-1.4\n")

    # Mixing supplement 1 and supplement 2 must be refused with a clear message.
    t2 = Table(
        statement="financial", year=2026, unit=Unit("", None, None, ""), parents=[], columns=[]
    )
    t2.supplement = 2
    reading.tables.append(t2)
    with pytest.raises(load.LoadError, match="mixes supplement numbers"):
        load.read_pdf(pdf, profile=SCHLESWIG_HOLSTEIN)

    # Mixing supplement 1 and a non-supplement table (None) must also be refused.
    t2.supplement = None
    with pytest.raises(load.LoadError, match="mixes supplement numbers"):
        load.read_pdf(pdf, profile=SCHLESWIG_HOLSTEIN)


def test_map_reading_preserves_supplement_number_and_supplement_part() -> None:
    """Supplementary budget tables map their supplement number and per-amount supplement_part."""
    cols = [
        Column(4, "plan", 2026, 200.0, part="previous"),
        Column(5, "plan", 2026, 260.0, part="more"),
        Column(6, "plan", 2026, 320.0, part="less"),
        Column(7, "plan", 2026, 380.0, part="new"),
    ]
    rows = _exact_rows("result", [cols[0], cols[3]], page=10)
    # Set more = 0, less = 0 (or adjust row 1 by +50 so row 10, 19, 23, 26 shift by +50)
    for rn, row in rows.items():
        prev = row.amounts[4]
        new = prev + (50 if rn in (1, 10, 19, 23, 26) else 0)
        row.amounts = {4: prev, 7: new}
        if new > prev:
            row.amounts[5] = new - prev

    tbl = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11100", None, "Gemeindeorgane"),
        parents=[],
        columns=cols,
        rows=rows,
        pages=[10],
        supplement=1,
    )
    mapped = map_reading(Reading(tables=[tbl], pages=10), profile=SCHLESWIG_HOLSTEIN)
    assert mapped.supplement == 1
    assert mapped.status_counts == {
        "exact": 1,
        "rounding": 0,
        "sums_only": 0,
        "unchecked": 0,
        "failed": 0,
        "incomplete": 0,
    }
    parts_seen = {amt.supplement_part for line in mapped.tables[0].lines for amt in line.amounts}
    assert parts_seen == {"previous", "more", "new"}


def test_resolve_document_title_falls_back_for_supplementary_budget() -> None:
    from haushalt.load import resolve_document_title

    assert (
        resolve_document_title(
            "",
            kind="supplementary_budget",
            year=2026,
            filename="1._Nachtragshaushalt_2026.pdf",
            supplement=1,
        )
        == "1. Nachtragshaushalt 2026"
    )


def test_read_pdf_refuses_an_empty_read(tmp_path, monkeypatch) -> None:
    """A document from which the reader read no table must not be loaded."""
    from haushalt import load

    pdf = tmp_path / "empty.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setattr(load, "run_reader_in_sandbox", lambda *_a, **_kw: Reading(pages=3))

    with pytest.raises(load.LoadError, match="no tables"):
        load.read_pdf(pdf, profile=SCHLESWIG_HOLSTEIN)


def test_load_reading_refuses_an_empty_read(musterstadt_dir) -> None:
    """Direct callers of load_reading cannot commit a load with zero tables."""
    from typing import Any, cast

    from haushalt.instance import load_instance, load_source
    from haushalt.load import load_reading

    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "budget_documents")

    with pytest.raises(LoadError, match="no tables"):
        load_reading(
            cast(Any, None),
            Reading(pages=5),
            instance=instance,
            source=source,
            plan_year=2026,
            filename="Haushaltsplan_2026.pdf",
            sha256="a" * 64,
            file_bytes=123,
            fetched_at="2026-12-16",
        )


def test_round_cents_half_away_from_zero() -> None:
    from haushalt.load import round_cents_half_away_from_zero

    assert round_cents_half_away_from_zero(0) == 0
    assert round_cents_half_away_from_zero(49) == 0
    assert round_cents_half_away_from_zero(50) == 1
    assert round_cents_half_away_from_zero(150) == 2
    assert round_cents_half_away_from_zero(250) == 3
    assert round_cents_half_away_from_zero(-49) == 0
    assert round_cents_half_away_from_zero(-50) == -1
    assert round_cents_half_away_from_zero(-150) == -2
    assert round_cents_half_away_from_zero(-250) == -3
    assert round_cents_half_away_from_zero(-135_905_966) == -1_359_060
    assert round_cents_half_away_from_zero(98_657_764) == 986_578


def test_map_reading_maps_annual_accounts_checks_cents_and_rounds_to_eur() -> None:
    cols = [
        Column(4, "result", 2023, 266.0),
        Column(5, "plan", 2024, 326.0),
        Column(6, "result", 2024, 386.0),
        Column(8, "carryover", 2025, 506.0),
    ]
    rows: dict[int, Row] = {}
    for n in range(1, 10):
        rows[n] = Row(
            n,
            75,
            words=[f"Income {n}"],
            amounts={4: 100_50, 5: 100_00, 6: 100_50},
            comparison=-50,
            dashes={8},
        )
    rows[10] = Row(
        10,
        75,
        words=["Erträge"],
        amounts={4: 904_50, 5: 900_00, 6: 904_50},
        operator="=",
        comparison=-450,
        dashes={8},
    )
    for n in range(11, 17):
        rows[n] = Row(
            n,
            75,
            words=[f"Expense {n}"],
            amounts={4: 50_25, 5: 50_00, 6: 50_25, 8: 10_50 if n == 13 else 0},
            comparison=-25,
        )
    rows[17] = Row(
        17,
        75,
        words=["Aufwendungen"],
        amounts={4: 301_50, 5: 300_00, 6: 301_50, 8: 10_50},
        operator="=",
        comparison=-150,
    )
    rows[18] = Row(
        18,
        75,
        words=["Ergebnis laufend"],
        amounts={4: 603_00, 5: 600_00, 6: 603_00, 8: -10_50},
        operator="=",
        comparison=-300,
    )
    rows[19] = Row(
        19, 75, words=["Finanzerträge"], amounts={4: 0, 5: 0, 6: 0}, comparison=0, dashes={8}
    )
    rows[20] = Row(
        20,
        75,
        words=["Finanzaufwendungen"],
        amounts={4: -10_50, 5: -10_00, 6: -10_50, 8: 0},
        operator="-",
        comparison=50,
    )
    rows[21] = Row(
        21,
        75,
        words=["Finanzergebnis"],
        amounts={4: -10_50, 5: -10_00, 6: -10_50, 8: 0},
        operator="=",
        comparison=50,
    )
    rows[22] = Row(
        22,
        75,
        words=["Jahresergebnis"],
        amounts={4: 592_50, 5: 590_00, 6: 592_50, 8: -10_50},
        operator="=",
        comparison=-250,
    )
    table = Table(
        statement="result",
        year=2024,
        unit=Unit("", None, None, ""),
        parents=[],
        columns=cols,
        rows=rows,
        pages=[75],
        overall=True,
        accounts=True,
        cents=True,
        comparison_column=7,
    )

    mapped = map_reading(Reading(tables=[table], pages=95), profile=SCHLESWIG_HOLSTEIN)

    assert len(mapped.units) == 1
    assert mapped.units[0].slug == "jahresabschluss"
    assert mapped.units[0].level == "Jahresabschluss"
    assert mapped.units[0].parent_index is None

    [mapped_table] = mapped.tables
    assert mapped_table.check_status == "exact"
    assert mapped_table.statement == "result"
    assert mapped_table.part == 1

    lines_by_row = {line.row_no: line for line in mapped_table.lines if line.item_no is None}
    assert lines_by_row[10].is_total is True
    assert lines_by_row[17].is_total is True
    assert lines_by_row[18].is_total is True
    assert lines_by_row[21].is_total is True
    assert lines_by_row[22].is_total is True
    assert lines_by_row[1].is_total is False
    assert lines_by_row[20].is_total is False

    # Row 20: -10.50 EUR -> -11 EUR (half away from zero) with exact -1050 cents preserved.
    r20_actual = next(a for a in lines_by_row[20].amounts if a.column_no == 6)
    assert (
        r20_actual.kind,
        r20_actual.fiscal_year,
        r20_actual.amount_eur,
        r20_actual.amount_cents,
    ) == (
        "result",
        2024,
        -11,
        -1050,
    )
    # Row 13 carryover: 10.50 EUR -> 11 EUR, kind == "carryover", fiscal_year == 2025.
    r13_carry = next(a for a in lines_by_row[13].amounts if a.column_no == 8)
    assert (
        r13_carry.kind,
        r13_carry.fiscal_year,
        r13_carry.amount_eur,
        r13_carry.amount_cents,
    ) == ("carryover", 2025, 11, 1050)


def test_map_reading_emits_financial_subrows_35a_to_35c() -> None:
    """Financial accounts sub-rows 35a-35c are mapped right after row 35 with exact cents."""
    cols = [
        Column(4, "result", 2024, 266.0),
        Column(5, "plan", 2025, 326.0),
        Column(6, "result", 2025, 386.0),
        Column(8, "carryover", 2026, 506.0),
    ]
    rows: dict[int, Row] = {}
    for n in (1, 9, 10, 16, 17, 18, 26, 27, 34, 35, 36):
        val = 10_000 if n in (1, 9, 17) else (0 if n in (10, 16, 18, 26, 27, 34, 35) else 7_000)
        rows[n] = Row(
            n,
            88,
            words=[f"Row {n}"],
            amounts={4: val, 5: val, 6: val, 8: 0},
            comparison=0,
        )
    subrows = {
        "35a": SubRow(
            "35a",
            88,
            words=["Einzahlungen", "fremde", "Mittel"],
            amounts={4: 2_000, 5: 2_000, 6: 2_000, 8: 0},
            operator="+",
            comparison=0,
        ),
        "35b": SubRow(
            "35b",
            88,
            words=["Auszahlungen", "fremde", "Mittel"],
            amounts={4: -5_000, 5: -5_000, 6: -5_000, 8: 0},
            operator="-",
            comparison=0,
        ),
        "35c": SubRow(
            "35c",
            88,
            words=["Saldo", "fremde", "Mittel"],
            amounts={4: -3_000, 5: -3_000, 6: -3_000, 8: 0},
            operator="=",
            comparison=0,
        ),
    }
    table = Table(
        statement="financial",
        year=2025,
        unit=Unit("", None, None, ""),
        parents=[],
        columns=cols,
        rows=rows,
        subrows=subrows,
        pages=[88],
        overall=True,
        accounts=True,
        cents=True,
        comparison_column=7,
    )

    mapped = map_reading(Reading(tables=[table], pages=90), profile=SCHLESWIG_HOLSTEIN)
    [mapped_table] = mapped.tables
    assert mapped_table.check_status == "exact"

    sub_lines = [line for line in mapped_table.lines if line.item_no in ("35a", "35b", "35c")]
    assert [(line.row_no, line.item_no, line.breakdown, line.is_total) for line in sub_lines] == [
        (35, "35a", False, False),
        (35, "35b", False, False),
        (35, "35c", False, True),
    ]
    pos_35 = next(
        line.position for line in mapped_table.lines if line.row_no == 35 and line.item_no is None
    )
    assert [line.position for line in sub_lines] == [pos_35 + 1, pos_35 + 2, pos_35 + 3]
    actual_35c = next(a for a in sub_lines[2].amounts if a.column_no == 6)
    assert (actual_35c.amount_eur, actual_35c.amount_cents) == (-30, -3_000)


def test_map_reading_marks_27_row_partial_result_totals() -> None:
    """A 27-row partial result plan uses PARTIAL_RESULT_27 total rows (10, 19, 20, 23, 24, 27)."""
    cols = [Column(4, "plan", 2026, 266.0)]
    values: dict[int, int] = dict.fromkeys(range(1, 28), 0)
    values[1] = 100
    values[10] = 100
    values[11] = 60
    values[18] = 5  # extra subtracted row in the 27-row variant
    values[19] = 55  # 11..17 - 18
    values[20] = 45  # 10 - 19
    values[24] = 45  # 20 + 23
    values[27] = 45  # 24 + 25 - 26
    rows = {n: Row(n, 1, words=[f"Row {n}"], amounts={4: val}) for n, val in values.items()}
    table = Table(
        statement="result",
        year=2026,
        unit=Unit("Produktbudget", "100", "1.1.1", "Test"),
        parents=[],
        columns=cols,
        rows=rows,
        pages=[1],
        overall=False,
    )

    mapped = map_reading(Reading(tables=[table], pages=1), profile=SCHLESWIG_HOLSTEIN)
    [mapped_table] = mapped.tables
    assert mapped_table.check_status == "exact"
    total_rows = sorted(line.row_no for line in mapped_table.lines if line.is_total)
    assert total_rows == [10, 19, 20, 23, 24, 27]


def test_map_reading_handles_older_cent_plan_overall_unit_and_framework_tree() -> None:
    """An older cent plan maps overall tables to `gesamthaushalt`, rounds cents to whole EUR, and builds the unit tree."""
    cols = [
        Column(5, "plan", 2019, 360.0),
        Column(6, "plan", 2020, 415.0),
    ]
    # Overall result plan (Muster 1: rows 1..22) in cents with half-euro rounding.
    ov_vals: dict[int, int] = dict.fromkeys(range(1, 23), 0)
    ov_vals[1] = 100_50  # 100.50 EUR -> 101 EUR
    ov_vals[10] = 100_50
    ov_vals[11] = 40_50  # 40.50 EUR -> 41 EUR
    ov_vals[17] = 40_50
    ov_vals[18] = 60_00
    ov_vals[22] = 60_00
    ov_rows = {n: Row(n, 92, words=[f"Row {n}"], amounts={5: v, 6: v}) for n, v in ov_vals.items()}
    overall_table = Table(
        statement="result",
        year=2020,
        unit=Unit("", None, None, ""),
        parents=[],
        columns=cols,
        rows=ov_rows,
        pages=[92],
        overall=True,
        cents=True,
        bare_plan=True,
    )

    # Partial result plan under Sachbereich -> Produktbereich -> Produktgruppe.
    sb = Unit("Sachbereich", "1", None, "Hauptamt")
    pb = Unit("Produktbereich", "11", "1.1", "Innere Verwaltung")
    pg = Unit("Produktgruppe", "111", "1.1.1", "Verwaltungssteuerung und -Service")
    part_vals: dict[int, int] = dict.fromkeys(range(1, 27), 0)
    part_vals[1] = 100_50
    part_vals[10] = 100_50
    part_vals[11] = 40_50
    part_vals[18] = 40_50
    part_vals[19] = 60_00
    part_vals[23] = 60_00
    part_vals[26] = 60_00
    part_rows = {
        n: Row(n, 101, words=[f"Row {n}"], amounts={5: v, 6: v}) for n, v in part_vals.items()
    }
    part_table = Table(
        statement="result",
        year=2020,
        unit=pg,
        parents=[sb, pb],
        columns=cols,
        rows=part_rows,
        pages=[101],
        overall=False,
        cents=True,
        bare_plan=True,
    )

    mapped = map_reading(
        Reading(tables=[overall_table, part_table], pages=101), profile=SCHLESWIG_HOLSTEIN
    )

    by_slug = {u.slug: (idx, u) for idx, u in enumerate(mapped.units)}
    assert set(by_slug) == {
        "gesamthaushalt",
        "sachbereich-1",
        "produktbereich-11",
        "produktgruppe-111",
    }
    assert by_slug["gesamthaushalt"][1].level == "Gesamthaushalt"
    assert by_slug["gesamthaushalt"][1].parent_index is None
    assert by_slug["sachbereich-1"][1].parent_index is None
    assert by_slug["produktbereich-11"][1].parent_index == by_slug["sachbereich-1"][0]
    assert by_slug["produktgruppe-111"][1].parent_index == by_slug["produktbereich-11"][0]

    ov_mapped, part_mapped = mapped.tables
    assert ov_mapped.check_status == "exact"
    assert part_mapped.check_status == "exact"
    r10 = next(line for line in ov_mapped.lines if line.row_no == 10 and line.item_no is None)
    amt_2020 = next(a for a in r10.amounts if a.fiscal_year == 2020)
    assert (amt_2020.amount_eur, amt_2020.amount_cents) == (101, 100_50)


def test_load_reading_uses_statutory_title_when_source_title_is_empty(tmp_path) -> None:
    """Empty source titles register as 'Haushaltsplan {year}' or 'Jahresabschluss {year}'."""
    from contextlib import contextmanager
    from typing import Any

    from haushalt.instance import AreaConfig, InstanceConfig, SourceConfig, StateDocument
    from haushalt.load import load_reading, resolve_document_title

    assert (
        resolve_document_title("", kind="budget_plan", year=2020, filename="haushaltsplan_2020.pdf")
        == "Haushaltsplan 2020"
    )
    assert (
        resolve_document_title(
            "   ",
            kind="annual_accounts",
            year=2024,
            filename="Jahresabschluss_2024_ohne_Teilrechnungen.pdf",
        )
        == "Jahresabschluss 2024"
    )
    assert (
        resolve_document_title(
            "Amtlicher Plan 2026", kind="budget_plan", year=2026, filename="hp.pdf"
        )
        == "Amtlicher Plan 2026"
    )
    assert (
        resolve_document_title(
            "", kind="budget_statute", year=2020, filename="haushaltssatzung_2020.pdf"
        )
        == "haushaltssatzung 2020"
    )

    inserted_titles: list[str] = []

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._next_id = 1
            self._returning_left = 0

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("SELECT id FROM core.area"):
                self._one = (1,)
            elif q.startswith("SELECT id FROM core.document"):
                self._one = None
            elif q.startswith("INSERT INTO core.document"):
                inserted_titles.append(str(params[2]))
                self._one = (self._next_id,)
                self._next_id += 1
            elif "RETURNING id" in q:
                self._one = (self._next_id,)
                self._next_id += 1
            else:
                self._one = None
            return self

        def executemany(
            self, query: str, params: list[tuple[Any, ...]], *, returning: bool = False
        ) -> None:
            if returning:
                self._returning_left = len(params)

        def fetchone(self) -> Any:
            if self._returning_left > 0:
                self._returning_left -= 1
                val = (self._next_id,)
                self._next_id += 1
                return val
            return self._one

        def nextset(self) -> bool:
            return self._returning_left > 0

    class _FakeConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    source = SourceConfig(
        id="test_docs",
        title="Budget documents",
        publisher="Stadt Musterstadt",
        address="https://example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        documents=(
            StateDocument(
                url="https://example.invalid/Finanzen/haushaltsplan_2020.pdf",
                title="",
                kind="budget_plan",
                year=2020,
                bytes=100,
            ),
            StateDocument(
                url="https://example.invalid/Finanzen/Jahresabschluss_2024_ohne_Teilrechnungen.pdf",
                title="",
                kind="annual_accounts",
                year=2024,
                bytes=200,
            ),
        ),
        toml_path=tmp_path / "sources" / "budget_documents.toml",
        state_path=tmp_path / "sources" / "budget_documents.state.json",
    )

    plan_cols = _columns("result", 2020)
    plan_table = Table(
        statement="result",
        year=2020,
        unit=Unit("Produktgruppe", "111", "1.1.1", "Steuerung"),
        parents=[],
        columns=plan_cols,
        rows=_exact_rows("result", plan_cols, page=1),
        pages=[1],
    )
    conn: Any = _FakeConn()
    load_reading(
        conn,
        Reading(tables=[plan_table], pages=1),
        instance=instance,
        source=source,
        plan_year=2020,
        filename="haushaltsplan_2020.pdf",
        sha256="a" * 64,
        file_bytes=100,
        fetched_at="2026-12-16",
    )

    acc_cols = [
        Column(5, "plan", 2024, 326.0),
        Column(6, "result", 2024, 386.0),
    ]
    acc_rows = {
        1: Row(1, 1, words=["Steuern"], amounts={5: 100, 6: 100}, comparison=0),
        10: Row(10, 1, words=["Erträge"], amounts={5: 100, 6: 100}, operator="=", comparison=0),
    }
    acc_table = Table(
        statement="result",
        year=2024,
        unit=Unit("", None, None, ""),
        parents=[],
        columns=acc_cols,
        rows=acc_rows,
        pages=[1],
        overall=True,
        accounts=True,
        cents=True,
        comparison_column=7,
    )
    load_reading(
        conn,
        Reading(tables=[acc_table], pages=1),
        instance=instance,
        source=source,
        plan_year=2024,
        filename="Jahresabschluss_2024_ohne_Teilrechnungen.pdf",
        sha256="b" * 64,
        file_bytes=200,
        fetched_at="2026-12-16",
    )

    assert inserted_titles == ["Haushaltsplan 2020", "Jahresabschluss 2024"]


def test_load_reading_updates_existing_document_title_when_resolved_title_changed(
    tmp_path,
) -> None:
    """Reloading an already-registered document updates a stale filename title in core.document."""
    from contextlib import contextmanager
    from typing import Any

    from haushalt.instance import AreaConfig, InstanceConfig, SourceConfig, StateDocument
    from haushalt.load import load_reading

    sha = "a" * 64
    docs_by_sha: dict[str, tuple[int, str]] = {sha: (42, "haushaltsplan 2020")}
    updates: list[tuple[str, int]] = []

    class _FakeCursor:
        def __init__(self) -> None:
            self._one: Any = None
            self._next_id = 100
            self._returning_left = 0

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
            q = " ".join(query.split())
            if q.startswith("SELECT id FROM core.area"):
                self._one = (1,)
            elif "FROM core.document WHERE sha256" in q:
                entry = docs_by_sha.get(str(params[0]))
                if entry is None:
                    self._one = None
                elif "SELECT id, title" in q:
                    self._one = entry
                else:
                    self._one = (entry[0],)
            elif q.startswith("UPDATE core.document SET title"):
                new_title, doc_id = str(params[0]), int(params[1])
                updates.append((new_title, doc_id))
                for key, (stored_id, _old_title) in list(docs_by_sha.items()):
                    if stored_id == doc_id:
                        docs_by_sha[key] = (stored_id, new_title)
                self._one = None
            elif "RETURNING id" in q:
                self._one = (self._next_id,)
                self._next_id += 1
            else:
                self._one = None
            return self

        def executemany(
            self, query: str, params: list[tuple[Any, ...]], *, returning: bool = False
        ) -> None:
            if returning:
                self._returning_left = len(params)

        def fetchone(self) -> Any:
            if self._returning_left > 0:
                self._returning_left -= 1
                val = (self._next_id,)
                self._next_id += 1
                return val
            return self._one

        def nextset(self) -> bool:
            return self._returning_left > 0

    class _FakeConn:
        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    source = SourceConfig(
        id="test_docs",
        title="Budget documents",
        publisher="Stadt Musterstadt",
        address="https://example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        documents=(
            StateDocument(
                url="https://example.invalid/Finanzen/haushaltsplan_2020.pdf",
                title="",
                kind="budget_plan",
                year=2020,
                bytes=100,
            ),
        ),
        toml_path=tmp_path / "sources" / "budget_documents.toml",
        state_path=tmp_path / "sources" / "budget_documents.state.json",
    )

    plan_cols = _columns("result", 2020)
    plan_table = Table(
        statement="result",
        year=2020,
        unit=Unit("Produktgruppe", "111", "1.1.1", "Steuerung"),
        parents=[],
        columns=plan_cols,
        rows=_exact_rows("result", plan_cols, page=1),
        pages=[1],
    )
    conn: Any = _FakeConn()

    first = load_reading(
        conn,
        Reading(tables=[plan_table], pages=1),
        instance=instance,
        source=source,
        plan_year=2020,
        filename="haushaltsplan_2020.pdf",
        sha256=sha,
        file_bytes=100,
        fetched_at="2026-12-16",
    )
    assert first.document_id == 42
    assert updates == [("Haushaltsplan 2020", 42)]
    assert docs_by_sha[sha] == (42, "Haushaltsplan 2020")

    # A second reload with the title already matching does not issue a redundant UPDATE.
    second = load_reading(
        conn,
        Reading(tables=[plan_table], pages=1),
        instance=instance,
        source=source,
        plan_year=2020,
        filename="haushaltsplan_2020.pdf",
        sha256=sha,
        file_bytes=100,
        fetched_at="2026-12-16",
    )
    assert second.document_id == 42
    assert updates == [("Haushaltsplan 2020", 42)]


def test_load_reading_refuses_supplement_whose_year_differs_from_plan_year(tmp_path) -> None:
    """Passing-review F3: loading a 2026 supplement with --plan-year 2025 raises LoadError naming both years."""
    from typing import Any

    from haushalt.instance import AreaConfig, InstanceConfig, SourceConfig, StateDocument
    from haushalt.load import LoadError, load_reading

    class _FailIfTouchedConn:
        def transaction(self) -> Any:
            raise AssertionError(
                "DB should not be touched when supplement year mismatches plan_year"
            )

    instance = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars="999990000000", name="Musterstadt", level="municipality"),
        root_levels=("Gesamtbudget",),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    source = SourceConfig(
        id="test_docs",
        title="Budget documents",
        publisher="Stadt Musterstadt",
        address="https://example.invalid/finanzen",
        licence="CC-BY-4.0",
        terms=None,
        documents=(
            StateDocument(
                url="https://example.invalid/Finanzen/1._Nachtragshaushalt_2026.pdf",
                title="1. Nachtragshaushalt 2026",
                kind="supplementary_budget",
                year=2026,
                bytes=100,
            ),
        ),
        toml_path=tmp_path / "sources" / "budget_documents.toml",
        state_path=tmp_path / "sources" / "budget_documents.state.json",
    )
    supp_cols = [
        Column(4, "plan", 2026, 200.0, part="previous"),
        Column(5, "plan", 2026, 260.0, part="more"),
        Column(6, "plan", 2026, 320.0, part="less"),
        Column(7, "plan", 2026, 380.0, part="new"),
    ]
    supp_rows = _exact_rows("result", [supp_cols[0], supp_cols[3]], page=5)

    # Case 1: table carries year=2026 and columns carry fiscal_year=2026, called with plan_year=2025.
    tbl_with_year = Table(
        statement="result",
        year=2026,
        unit=Unit("Produkt", "11100", None, "Steuerung"),
        parents=[],
        columns=supp_cols,
        rows=supp_rows,
        pages=[5],
        supplement=1,
    )
    with pytest.raises(LoadError) as exc1:
        load_reading(
            _FailIfTouchedConn(),  # type: ignore[arg-type]
            Reading(tables=[tbl_with_year], pages=10),
            instance=instance,
            source=source,
            plan_year=2025,
            filename="1._Nachtragshaushalt_2026.pdf",
            sha256="a" * 64,
            file_bytes=100,
            fetched_at="2026-12-02",
        )
    assert "2026" in str(exc1.value) and "2025" in str(exc1.value)

    # Case 2: table.year is None, supplement columns carry fiscal_year=2026, called with plan_year=2025.
    tbl_no_year = Table(
        statement="result",
        year=None,
        unit=Unit("Produkt", "11100", None, "Steuerung"),
        parents=[],
        columns=supp_cols,
        rows=supp_rows,
        pages=[5],
        supplement=1,
    )
    with pytest.raises(LoadError) as exc2:
        load_reading(
            _FailIfTouchedConn(),  # type: ignore[arg-type]
            Reading(tables=[tbl_no_year], pages=10),
            instance=instance,
            source=source,
            plan_year=2025,
            filename="1._Nachtragshaushalt_2026.pdf",
            sha256="a" * 64,
            file_bytes=100,
            fetched_at="2026-12-02",
        )
    assert "2026" in str(exc2.value) and "2025" in str(exc2.value)
