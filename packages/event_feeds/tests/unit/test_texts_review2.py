"""Second review of the event texts: numbers beside prices, web addresses, lines and cuts."""

from __future__ import annotations

import re
import time
from itertools import product

import pytest

from event_feeds.contacts import strip_contacts
from event_feeds.models import Note
from event_feeds.text_clean import CONTACT_PLACEHOLDER, clean_event_text

pytestmark = pytest.mark.unit

# The digits 6 to 9 stand in the numbers only, so one of them left over is a leak.
PHONES = (
    "04523 9987",
    "04523/9987",
    "04523 99 88 77",
    "0171 6987698",
    "0171 / 698 76 98",
    "+49 4523 998877",
    "(04523) 998877",
    "04523-998 877",
    "Tel. 9988",
    "Tel. 04523 98 76 98",
)
SEPARATORS = (" ", " - ", " / ", ", ", "; ", " – ", "-", "/", "\n", "\n\n", " (", ". ", " und ")
PRICES = (
    "12 €",
    "12,50 €",
    "5 Euro",
    "1.200 €",
    "50 Cent",
    "0,50 €",
    "€ 12",
    "€12",
    "Euro 5,-",
    "EUR 5,00",
    "5 € 2 €",
    "10–25 €",
)


def _clean(raw: str, *, is_html: bool = False) -> tuple[str, list[Note]]:
    notes: list[Note] = []
    return clean_event_text(raw, record_idx=0, notes=notes, is_html=is_html) or "", notes


@pytest.mark.parametrize("phone", PHONES)
def test_no_number_survives_beside_a_price(phone: str) -> None:
    for separator, price in product(SEPARATORS, PRICES):
        for raw in (f"{phone}{separator}{price}", f"{price}{separator}{phone}"):
            text, notes = _clean(raw)
            title, changed = strip_contacts(raw)
            assert not re.search(r"[6-9]", text), f"{raw!r} -> {text!r}"
            assert not re.search(r"[6-9]", title or ""), f"{raw!r} -> {title!r}"
            assert CONTACT_PLACEHOLDER in text
            assert changed
            assert [note.code for note in notes] == ["contact_removed"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Anmeldung 04523/1234\n€ 12 pro Person", "€ 12 pro Person"),
        ("Anmeldung: 0171 / 234 56 78\nEuro 5,- Kostenbeitrag", "Euro 5,- Kostenbeitrag"),
        ("Anmeldung 04523 1234\n\nEUR 8,00 Eintritt", "EUR 8,00 Eintritt"),
        ("Info 04523 1234 € 5 Eintritt", "€ 5 Eintritt"),
        ("Tel. 04523 12 34 56\n€ 10", "€ 10"),
        ("Info 04523 1234 - 12,50 € Eintritt", "12,50 € Eintritt"),
    ],
)
def test_price_beside_a_number_stays(raw: str, expected: str) -> None:
    text, _notes = _clean(raw)
    assert text.endswith(expected)
    assert (strip_contacts(raw)[0] or "").endswith(expected)


@pytest.mark.parametrize(
    "raw",
    ["Eintritt 5 €, Kinder 2 €", "5 € 2 €", "0,50 € 1 €", "€ 12", "Kombi 08/15 €", "1.200 € 500 €"],
)
def test_prices_alone_stay(raw: str) -> None:
    assert _clean(raw) == (raw, [])
    assert strip_contacts(raw) == (raw, False)


@pytest.mark.parametrize(
    "address",
    [
        "erika [PUNKT] muster [AT] neubach [PUNKT] example",
        "e (punkt) m (punkt) muster (at) neubach (dot) example",
        "erika[.]muster{ät}neubach[.]example",
        "erika [dot] muster@neubach.example",
    ],
)
def test_spelled_out_address_leaves_no_part(address: str) -> None:
    raw = f"Bei Frau Berg oder per E-Mail: {address}\nBis bald"
    text, notes = _clean(raw)
    assert text == f"Bei Frau Berg oder {CONTACT_PLACEHOLDER}\nBis bald"
    assert [note.code for note in notes] == ["contact_removed"]
    title, changed = strip_contacts(f"Bowling, {address}")
    assert (title, changed) == ("Bowling", True)


def test_a_spelled_out_dot_alone_is_no_address() -> None:
    raw = "Erster Satz (Punkt) zweiter Satz [Punkt] Ende"
    assert _clean(raw) == (raw, [])


def test_web_address_without_scheme_stays_whole() -> None:
    raw = "Karten: www.tickets.example/event/0452320260715."
    assert _clean(raw) == (raw, [])
    text, notes = _clean("Karten: www.verein.example/?tel=04523998877 oder vor Ort")
    assert text == f"Karten: {CONTACT_PLACEHOLDER} oder vor Ort"
    assert [note.code for note in notes] == ["contact_removed"]


@pytest.mark.parametrize("is_html", [False, True])
def test_lines_stay_where_no_tag_breaks_them(is_html: bool) -> None:
    """An RSS description may be plain text with line breaks, too."""
    raw = "Programm:\n15 Uhr <b>Kaffee</b>\n16 Uhr Musik\n\nMehr: <a href='https://x.example/'>hier</a>"
    expected = "Programm:\n15 Uhr Kaffee\n16 Uhr Musik\n\nMehr: hier"
    assert _clean(raw, is_html=is_html)[0] == expected
    assert _clean("Wann: 17 Uhr\nWo: Saal", is_html=is_html)[0] == "Wann: 17 Uhr\nWo: Saal"
    assert _clean("Eins<br />\nZwei\nDrei", is_html=is_html)[0] == "Eins\nZwei Drei"


@pytest.mark.parametrize("raw", ["<b " * 20_000, "<b " + "=" * 60_000 + "<", "<a b=" * 12_000])
@pytest.mark.parametrize("is_html", [False, True])
def test_tags_that_never_close_take_no_longer(raw: str, is_html: bool) -> None:
    start = time.perf_counter()
    _clean(raw, is_html=is_html)
    assert time.perf_counter() - start < 2


def test_text_cut_before_the_search_for_contacts_says_so() -> None:
    raw = "gast@neubach.example " * 2_600 + "Und hier steht noch ein letzter Satz."
    text, notes = _clean(raw)
    assert text == f"{CONTACT_PLACEHOLDER}…"
    assert [note.code for note in notes] == ["contact_removed", "text_truncated"]


def test_number_at_the_first_cut_leaves_no_rest() -> None:
    raw = "gast@neubach.example " * 2_380 + "und Ruf 0171 698 76 98 " + "Ende " * 100
    text, _notes = _clean(raw)
    assert not re.search(r"\d", text)
