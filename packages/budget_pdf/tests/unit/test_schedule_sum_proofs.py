"""Every sum proof of the schedule reader turns red on a wrong printed figure.

One page per layout, printed right once and wrong once: a check that compared the printed
figure with itself would pass both. The geometry is that of the archived documents, the figures are invented.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import pytest

from budget_pdf.schedules import _clean_printed_label, _match_row_spec, read_schedules_pages
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import get_state_profile
from haushaltsrecht.schedule_forms import ScheduleRowSpec
from malenter.schedule_reading import ScheduleReading, ScheduleTable

pytestmark = pytest.mark.unit

type Cells = Sequence[tuple[float, str]]


def _page(rows: Sequence[Cells], *, repaired: int = 0, decoded: bool = False) -> Page:
    """Lay out one printed line per entry, top to bottom."""
    lines = []
    for idx, cells in enumerate(rows):
        y0 = 760.0 - 18.0 * idx
        lines.append(
            Line(
                words=[
                    Word(text=t, x0=x, x1=x + max(6.0, len(t) * 4.5), y0=y0, y1=y0 + 9.0)
                    for x, t in cells
                ]
            )
        )
    return Page(number=7, lines=lines, repaired=repaired, decoded=decoded)


def _read(page: Page, kind: str, year: int = 2025) -> ScheduleReading:
    return read_schedules_pages(
        [page], document_kind=kind, document_year=year, profile=get_state_profile("SH")
    )


def _table(page: Page, schedule: str, kind: str, year: int = 2025) -> ScheduleTable:
    return next(t for t in _read(page, kind, year).tables if t.schedule == schedule)


def _ve(total: str) -> list[Cells]:
    return [
        [(50, "§ 1 Abs. 2 Nr. 4 GemHVO-Doppik")],
        [
            (
                50,
                "Übersicht über die aus Verpflichtungsermächtigungen voraussichtlich fällig werdenden Auszahlungen",
            )
        ],
        [(260, "in TEUR")],
        [(260, "2027"), (330, "2028"), (400, "2029ff")],
        [(50, "1"), (260, "2"), (330, "3"), (400, "4")],
        [(50, "Haushaltsplan 2026"), (260, "5.000"), (330, "2.000"), (400, "500")],
        [(50, "Haushaltsplan 2025"), (260, "1.000"), (330, "0"), (400, "5")],
        [(50, "Summe"), (260, total), (330, "2.000"), (400, "505")],
    ]


def _credit_like(total: str) -> list[Cells]:
    return [
        [(50, "§ 6 Abs. 1 Nr. 9 GemHVO-Doppik")],
        [(50, "Übersicht über die Verpflichtungen aus kreditähnlichen Rechtsgeschäften")],
        [(260, "in EUR")],
        [(260, "2025"), (330, "2026"), (400, "2027")],
        [(50, "Bezeichnung"), (160, "Beginn"), (210, "Ende")],
        [(50, "Mietkauf A"), (260, "12.000,00"), (330, "12.000,00"), (400, "6.000,00")],
        [(50, "Mietkauf B"), (260, "8.000,00"), (330, "8.000,00"), (400, "4.000,00")],
        [(50, "Summe"), (260, total), (330, "20.000,00"), (400, "10.000,00")],
    ]


def _equity(total: str, change: str = "150,00") -> list[Cells]:
    xs = (220, 285, 350, 415, 480, 545)

    def row(label: str, *vals: str) -> Cells:
        return [(50, label), *zip(xs, vals, strict=True)]

    return [
        [(50, "Rücklagenentwicklung")],
        [(240, "in EUR")],
        [
            *zip(
                xs,
                ("31.12.2021", "31.12.2022", "31.12.2023", "31.12.2024", "31.12.2025"),
                strict=False,
            ),
            (545, "Veränderung"),
        ],
        row("Allgemeine Rücklage", *["4.000,00"] * 4, "4.100,00", "100,00"),
        row("Ergebnisrücklage", *["500,00"] * 4, "550,00", "50,00"),
        row("Summe Eigenkapital", *["4.500,00"] * 4, total, change),
    ]


def _debt_overview(total: str) -> list[Cells]:
    return [
        [(50, "Schuldenübersicht")],
        [
            (50, "Bilanzposition"),
            (250, "31.12.2024"),
            (340, "31.12.2025"),
            (430, "Veränderung"),
            (520, "in %"),
        ],
        [
            (50, "Verbindlichkeiten gesamt"),
            (250, "1.000,00"),
            (340, total),
            (430, "100,00"),
            (520, "10,00"),
        ],
        [
            (50, "Krediten für Investitionen"),
            (250, "800,00"),
            (340, "850,00"),
            (430, "50,00"),
            (520, "6,25"),
        ],
        [(50, "Kassenkrediten"), (250, "0,00"), (340, "0,00"), (430, "0,00"), (520, "0,00")],
        [
            (50, "Andere Verbindlichkeiten"),
            (250, "200,00"),
            (340, "250,00"),
            (430, "50,00"),
            (520, "25,00"),
        ],
    ]


def _third_party(closing: str) -> list[Cells]:
    return [
        [(50, "Finanzrechnung 2025")],
        [(50, "Fremde Finanzmittel nach § 14 GemHVO-Doppik"), (300, "in EUR")],
        [(50, "Bestand Vorjahr"), (300, "1.000,50")],
        [(50, "+ Einzahlungen"), (300, "500,25")],
        [(50, "- Auszahlungen"), (300, "300,75-")],
        [(50, "= Bestand Haushaltsjahr"), (300, closing)],
    ]


def _nr2(closing: str) -> list[Cells]:
    xs = (160, 230, 300, 370)
    return [
        [(50, "§ 6 Abs. 1 Nr. 2 GemHVO")],
        [(50, "in TEUR")],
        [(50, "1"), *zip(xs, "2345", strict=True)],
        [(50, "Ist 2024"), *zip(xs, ("10.000", "2.000", "1.000", closing), strict=True)],
    ]


@pytest.mark.parametrize(
    ("schedule", "kind", "right", "wrong", "kinds", "printed", "computed"),
    [
        pytest.param(
            "ve_maturities",
            "budget_plan",
            _ve("6.000"),
            _ve("6.900"),
            {"vertical_sum"},
            "6900000",
            "6000000",
            id="commitment maturities",
        ),
        pytest.param(
            "credit_like_nr9",
            "budget_plan",
            _credit_like("20.000,00"),
            _credit_like("29.000,00"),
            {"vertical_sum"},
            "29000",
            "20000",
            id="credit-like transactions",
        ),
        pytest.param(
            "equity_reserves_5yr",
            "annual_accounts",
            _equity("4.650,00"),
            _equity("4.950,00", "450,00"),
            {"vertical_sum"},
            "4950",
            "4650",
            id="equity",
        ),
        pytest.param(
            "equity_reserves_5yr",
            "annual_accounts",
            _equity("4.650,00"),
            _equity("4.650,00", "950,00"),
            {"yoy_change"},
            "950",
            "150",
            id="equity, change on the year before",
        ),
        pytest.param(
            "debt_overview_report",
            "annual_accounts",
            _debt_overview("1.100,00"),
            _debt_overview("1.900,00"),
            {"vertical_sum"},
            "1900",
            "1100",
            id="debt overview",
        ),
        pytest.param(
            "third_party_funds_memo",
            "annual_accounts",
            _third_party("1.200,00"),
            _third_party("1.900,00"),
            {"rollforward"},
            "1900",
            "1200",
            id="third-party money",
        ),
    ],
)
def test_a_wrong_printed_total_fails_with_both_figures(
    schedule: str,
    kind: str,
    right: list[Cells],
    wrong: list[Cells],
    kinds: set[str],
    printed: str,
    computed: str,
) -> None:
    good = _table(_page(right), schedule, kind)
    assert good.check_status == "exact"
    assert good.checks

    bad = _table(_page(wrong), schedule, kind)
    assert bad.check_status == "failed"
    failed = {
        (c.check_kind, c.printed_value, c.computed_value)
        for c in bad.checks
        if c.status == "failed"
    }
    assert {(k, Decimal(printed), Decimal(computed)) for k in kinds} <= failed


@pytest.mark.parametrize(
    ("closing", "status"), [("11.000", "exact"), ("11.001", "rounding"), ("11.002", "failed")]
)
def test_the_tolerance_is_one_printed_unit(closing: str, status: str) -> None:
    assert _table(_page(_nr2(closing)), "loans_nr2", "budget_plan", 2026).check_status == status


@pytest.mark.parametrize("damage", [{"repaired": 120}, {"decoded": True}])
def test_a_repaired_page_counts_only_with_sums_that_hold(damage: dict[str, int]) -> None:
    repaired, decoded = damage.get("repaired", 0), bool(damage.get("decoded"))
    good = _read(_page(_nr2("11.000"), repaired=repaired, decoded=decoded), "budget_plan", 2026)
    assert "loans_nr2" in {t.schedule for t in good.tables}

    bad = _read(_page(_nr2("19.000"), repaired=repaired, decoded=decoded), "budget_plan", 2026)
    assert "loans_nr2" not in {t.schedule for t in bad.tables}
    assert "loans_nr2" in {u.schedule for u in bad.unreadable}


def _nr4(*body: Cells) -> list[Cells]:
    return [
        [(50, "§ 6 Abs. 1 Nr. 4 GemHVO")],
        [(50, "Stand der Sonderrücklage, der Sonderposten und der Rückstellungen")],
        [(250, "in TEUR")],
        [(50, "1"), (120, "2"), *_six("3", "4", "5", "6", "7", "8")],
        *body,
    ]


def _six(*vals: str) -> Cells:
    return list(zip((250, 300, 350, 400, 450, 500), vals, strict=True))


def _nr4_labels(*body: Cells) -> dict[str, str | None]:
    lines = _page(_nr4(*body)).lines
    # The rows of this schedule stand closer together than those of the others.
    for idx, line in enumerate(lines):
        y0 = 760.0 - 11.0 * idx
        line.words[:] = [
            Word(text=w.text, x0=w.x0, x1=w.x1, y0=y0, y1=y0 + 9.0) for w in line.words
        ]
    table = _table(Page(number=7, lines=lines), "reserves_provisions_nr4", "budget_plan", 2026)
    return {r.row_key: r.printed_label for r in table.rows}


FIGURES = _six("100", "100", "100", "0", "10", "90")


def test_a_wrapped_section_heading_is_no_row_label() -> None:
    """The archived page prints "Rückstellungen nach", "3", "§ 24 GemHVO" and then row 3.1."""
    labels = _nr4_labels(
        [(80, "Rückstellungen nach")],
        [(50, "3")],
        [(80, "§ 24 GemHVO")],
        [(50, "3.1"), (80, "Pensionsrückstellungen"), *FIGURES],
    )
    assert labels["provisions_pensions"] == "3.1 Pensionsrückstellungen"


def test_a_blank_row_does_not_own_the_label_of_the_next_one() -> None:
    labels = _nr4_labels(
        [(50, "3.9"), (80, "Instandhaltungsrückstellungen")],
        [(80, "Rückstellungen für")],
        [(80, "Verbindlichkeiten für")],
        [(50, "3.10"), (80, "Lieferungen und Leistungen, für"), *FIGURES],
        [(80, "Die keine Rechnung vorliegt")],
    )
    assert labels["provisions_outstanding_invoices"] == (
        "3.10 Rückstellungen für Verbindlichkeiten für Lieferungen und Leistungen, für "
        "Die keine Rechnung vorliegt"
    )


def test_a_row_is_matched_by_its_own_line_not_by_text_above_it() -> None:
    labels = _nr4_labels(
        [(80, "Pensionsrückstellungen")],
        [(50, "3.13"), (80, "Verfahrensrückstellungen"), *FIGURES],
    )
    assert set(labels) == {"provisions_litigation"}


def test_of_two_unrelated_labels_the_first_of_the_form_wins() -> None:
    first = ScheduleRowSpec(key="first", label_tokens=("kredite",))
    longer = ScheduleRowSpec(key="longer", label_tokens=("verbindlichkeiten",))
    match = _match_row_spec(
        None, "kredite und andere verbindlichkeiten", (first, longer), prefer_label_first=True
    )
    assert match == (1, first)


@pytest.mark.parametrize(
    ("printed", "label"),
    [
        ("Eigenbetriebe und andere Sondervermögen2", "Eigenbetriebe und andere Sondervermögen"),
        ("Kommunalunternehmen (>50%)3", "Kommunalunternehmen (>50%)"),
        ("Geldmarktpapiere*", "Geldmarktpapiere"),
        ("Leasing GM41", "Leasing GM41"),
        ("bis", None),
        ("684 Einzahlungen aus der Veräußerung von", None),
    ],
)
def test_a_label_carries_no_footnote_mark_and_is_no_fragment(
    printed: str, label: str | None
) -> None:
    assert _clean_printed_label(printed) == label


def test_a_label_that_lost_a_header_line_is_none() -> None:
    assert _clean_printed_label("Rechtsgeschäfte", ("kreditähnliche",)) is None
    assert _clean_printed_label("Kredite nach 95 g GO", ("kredite nach § 95",)) is not None


def test_opening_stocks_stand_on_the_first_of_january() -> None:
    nr2 = _table(_page(_nr2("11.000")), "loans_nr2", "budget_plan", 2026)
    assert {(r.row_key, r.as_of_date) for r in nr2.rows if "stock" in r.column_meaning} == {
        ("loans_opening", "2024-01-01"),
        ("loans_closing", "2024-12-31"),
    }
    memo = _table(_page(_third_party("1.200,00")), "third_party_funds_memo", "annual_accounts")
    assert {(r.row_key, r.as_of_date) for r in memo.rows if "stock" in r.column_meaning} == {
        ("third_party_opening", "2025-01-01"),
        ("third_party_closing", "2025-12-31"),
    }
