"""Units and footnote marks an overview may print in a spelling the profile does not name."""

from __future__ import annotations

from decimal import Decimal

import pytest

from budget_pdf.holdings import read_holdings_pages
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.holdings_reading import HoldingsReading

pytestmark = pytest.mark.unit

NOTE = "vorläufige Werte"


def _w(x0: float, text: str, y: float, width: float | None = None) -> Word:
    return Word(text, x0, x0 + (width if width is not None else 5.0 * len(text)), y, y + 9.0)


def _row(y: float, *cells: tuple[float, str]) -> Line:
    return Line(words=tuple(_w(x, text, y) for x, text in cells))


def _unit(x: float, y: float, unit: str, step: float = 28.0) -> tuple[Word, ...]:
    return tuple(_w(x + step * i, part, y) for i, part in enumerate(unit.split()))


def _read(page: Page) -> HoldingsReading:
    return read_holdings_pages(
        [page], document_kind="budget_plan", document_year=2025, profile=SCHLESWIG_HOLSTEIN
    )


def _nr13(unit: str = "in TEUR", cells: tuple[Word, ...] = (), foot: str = f"* {NOTE}") -> Page:
    fixed = ((70.0, "Musterwerke GmbH"), (220.0, "500"), (260.0, "500"), (290.0, "100%"))
    return Page(
        number=5,
        lines=[
            _row(790, (50, "§ 6 Abs. 1 Nr. 13 GemHVO")),
            Line(words=_unit(210, 750, unit)),
            _row(730, (325, "2023"), (365, "2024")),
            _row(700, (120, "1"), (220, "2"), (260, "3"), (295, "4"), (330, "5"), (370, "6")),
            _row(680, (70, "III."), (90, "Gesellschaften")),
            Line(words=(*(_w(x, t, 660) for x, t in fixed), _w(327, "10", 660), *cells)),
            _row(320, (70, foot)),
        ],
    )


def _nr14(unit: str, *rows: Line) -> Page:
    return Page(
        number=6,
        lines=[
            _row(790, (50, "§ 6 Abs. 1 Nr. 14 GemHVO")),
            Line(words=_unit(260, 750, unit)),
            _row(720, (55, "lfd-Nr"), (300, "Musterwerke GmbH")),
            *(rows or (_row(690, (60, "1."), (90, "Eigenkapital Ende 2023"), (320, "2.500")),)),
        ],
    )


def _nr15(unit: str) -> Page:
    return Page(
        number=66,
        lines=[
            _row(790, (50, "§ 6 Abs. 1 Nr. 15 GemHVO")),
            _row(760, (70, "1)"), (90, "Musterwerke GmbH")),
            Line(words=_unit(200, 738, unit)),
            _row(730, (100, "1"), (200, "2"), (270, "3"), (340, "4"), (410, "5")),
            _row(710, (95, "2024"), (200, "300"), (270, "120"), (340, "20"), (410, "400")),
        ],
    )


def _nr16(mark: str) -> Page:
    return Page(
        number=66,
        lines=[
            _row(790, (50, "§ 6 Abs. 1 Nr. 16 GemHVO")),
            _row(760, (70, "1)"), (90, "Musterwerke GmbH")),
            _row(745, (180, "Haushaltsansatz"), (265, "Ist")),
            _row(738, (200, "in"), (215, "TEUR")),
            _row(730, (100, "1"), (200, "2"), (270, "3"), (340, "4"), (410, "5"), (480, "6")),
            _row(710, (95, "2024"), (118, mark), (200, "300"), (270, "120")),
            _row(600, (70, f"{mark} {NOTE}")),
        ],
    )


def _nr17_columns(unit: str) -> Page:
    return Page(
        number=8,
        lines=[
            _row(790, (50, "§ 6 Abs. 1 Nr. 17 GemHVO")),
            Line(words=_unit(200, 760, unit)),
            _row(730, *((60.0 + i * 36, str(i + 1)) for i in range(14))),
            _row(700, (50, "2024"), (94, "8,00"), (130, "1,00"), (346, "9,00")),
        ],
    )


def _nr17_rows(unit: str) -> Page:
    label = (_w(60, "Kredite", 720), _w(180, "1", 720))
    printed = tuple(_w(190 + 12 * i, p, 720, 10.0) for i, p in enumerate(unit.split()))
    values = (_w(270, "8.000", 720), _w(330, "8.100", 720), _w(390, "8.200", 720))
    return Page(
        number=9,
        lines=[
            _row(760, (50, "§ 6 Abs. 1 Nr. 17 GemHVO")),
            _row(740, (60, "Haushaltsjahre"), (270, "2023"), (330, "2024"), (390, "2025")),
            Line(words=(*label, *printed, *values)),
        ],
    )


@pytest.mark.parametrize("unit", ["in T EUR", "in T €", "in T Euro", "T EUR"])
@pytest.mark.parametrize("build", [_nr13, _nr14, _nr15, _nr17_columns, _nr17_rows])
def test_thousands_unit_printed_with_a_space_is_refused(build, unit: str) -> None:
    with pytest.raises(ValueError, match="unit"):
        _read(build(unit))


@pytest.mark.parametrize(
    "unit", ["in Hunderttausend", "x 1.000", "in vollen EUR", "in HTEUR", "in k€", "in Mio. DM"]
)
def test_undeclared_unit_words_are_refused(unit: str) -> None:
    with pytest.raises(ValueError, match="unit"):
        _read(_nr13(unit))


def test_two_declared_units_beside_each_other_stay_one_unit_each() -> None:
    """A declared unit followed by a word and the bare currency is no unknown unit."""
    reading = _read(_nr13("in TEUR"))
    payment = next(f for f in reading.facts if f.metric == "holder_payment")
    assert abs(payment.value) == Decimal(10_000)


@pytest.mark.parametrize("mark", ["*", "1)"])
def test_nr16_row_mark_as_a_word_beside_the_year(mark: str) -> None:
    facts = _read(_nr16(mark)).facts
    assert facts
    assert {f.footnote for f in facts} == {NOTE}


@pytest.mark.parametrize("mark", ["a)", "†", "¹", "¹)"])
def test_other_marks_beside_a_figure_are_reported(mark: str) -> None:
    reading = _read(_nr13(cells=(_w(341, mark, 660, 5.0),), foot=f"{mark} {NOTE}"))
    payment = next(f for f in reading.facts if f.metric == "holder_payment")
    assert payment.footnote == NOTE or reading.skipped


def test_minus_printed_behind_a_figure_is_refused() -> None:
    with pytest.raises(ValueError, match="minus"):
        _read(_nr13(cells=(_w(340, "-", 660, 4.0),)))


def test_nr14_two_different_results_of_one_year_are_refused() -> None:
    page = _nr14(
        "in TEUR",
        _row(690, (60, "2."), (90, "Jahresüberschuss 2024"), (320, "77")),
        _row(670, (60, "3."), (90, "Jahresfehlbetrag 2024"), (320, "12")),
    )
    with pytest.raises(ValueError, match="two results"):
        _read(page)


@pytest.mark.parametrize(
    ("year", "basis", "inferred"), [(2022, "unstated", False), (2025, "plan", True)]
)
def test_nr14_unlabelled_result_is_a_plan_only_from_the_budget_year_on(
    year: int, basis: str, inferred: bool
) -> None:
    page = _nr14("in TEUR", _row(690, (60, "2."), (90, f"Jahresüberschuss {year}"), (320, "77")))
    (fact,) = _read(page).facts
    assert (fact.basis, fact.basis_inferred) == (basis, inferred)
