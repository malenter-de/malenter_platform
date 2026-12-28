"""Red-first regression tests for review_1 findings H1, M1, L1 and L4 in event_feeds."""

from __future__ import annotations

import time

import pytest

from event_feeds.contacts import strip_contacts
from event_feeds.models import Note
from event_feeds.text_clean import CONTACT_PLACEHOLDER, clean_event_text

pytestmark = pytest.mark.unit


class TestReview1PhoneNextToPrice:
    """H1: a phone number followed by a price must be removed in both text and title."""

    @pytest.mark.parametrize(
        ("raw", "forbidden_tokens", "kept_tokens"),
        [
            ("Anmeldung 04523/1234 - 12 € pro Person", ("04523", "1234"), ("12 €", "pro Person")),
            ("Karten 04523 998 - 15 Euro", ("04523", "998"), ("15 Euro",)),
            ("0171 / 234 56 78 / 12 €", ("0171", "234", "56", "78"), ("12 €",)),
            ("Tel. 04523 12 34 56 – 10 Euro", ("04523", "12", "34", "56"), ("10 Euro",)),
            (
                "Tel. 04523 1234 / 15 € Kostenbeitrag",
                ("04523", "1234"),
                ("15 €", "Kostenbeitrag"),
            ),
        ],
    )
    def test_phone_next_to_price_is_replaced_in_text(
        self,
        raw: str,
        forbidden_tokens: tuple[str, ...],
        kept_tokens: tuple[str, ...],
    ) -> None:
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got is not None
        assert CONTACT_PLACEHOLDER in got
        assert Note(code="contact_removed", record=0, field="text") in notes
        for tok in forbidden_tokens:
            assert tok not in got, f"phone token {tok!r} leaked in {got!r}"
        for tok in kept_tokens:
            assert tok in got, f"price/text token {tok!r} lost in {got!r}"

    @pytest.mark.parametrize(
        ("raw", "forbidden_tokens", "kept_tokens"),
        [
            ("Anmeldung 04523/1234 - 12 € pro Person", ("04523", "1234"), ("12 €", "pro Person")),
            ("Karten 04523 998 - 15 Euro", ("04523", "998"), ("15 Euro",)),
            ("0171 / 234 56 78 / 12 €", ("0171", "234", "56", "78"), ("12 €",)),
            ("Tel. 04523 12 34 56 – 10 Euro", ("04523", "12", "34", "56"), ("10 Euro",)),
            (
                "Tel. 04523 1234 / 15 € Kostenbeitrag",
                ("04523", "1234"),
                ("15 €", "Kostenbeitrag"),
            ),
        ],
    )
    def test_phone_next_to_price_is_stripped_in_title(
        self,
        raw: str,
        forbidden_tokens: tuple[str, ...],
        kept_tokens: tuple[str, ...],
    ) -> None:
        got, changed = strip_contacts(raw)
        assert changed is True
        assert got is not None
        for tok in forbidden_tokens:
            assert tok not in got, f"phone token {tok!r} leaked in title {got!r}"
        for tok in kept_tokens:
            assert tok in got, f"price/text token {tok!r} lost in title {got!r}"

    def test_genuine_price_ranges_remain_intact(self) -> None:
        raw = "Eintritt 10,00–25,00 € (Kinder 5 - 12 Euro, Kombi 8/15 €, Gruppe 100 bis 250 EUR)."
        notes: list[Note] = []
        assert clean_event_text(raw, record_idx=0, notes=notes) == raw
        assert notes == []
        stripped, changed = strip_contacts(raw)
        assert changed is False
        assert stripped == raw


class TestReview1UrlsWithDigits:
    """M1: numeric IDs inside HTTP(S) URLs stay intact; contact URLs are replaced whole."""

    @pytest.mark.parametrize(
        "raw",
        [
            "Karten: https://tickets.example/event/0452320260715 bitte",
            "https://www.example.org/node/06131234567",
            "https://x.example/?id=0301234567",
        ],
    )
    def test_url_with_digits_keeps_its_address(self, raw: str) -> None:
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got == raw
        assert CONTACT_PLACEHOLDER not in (got or "")
        assert notes == []

    def test_html_link_with_digit_id_not_flagged_as_contact(self) -> None:
        notes: list[Note] = []
        got = clean_event_text(
            '<p>Karten <a href="https://tickets.example/t/04523998877">hier</a> bestellen.</p>',
            record_idx=0,
            notes=notes,
            is_html=True,
        )
        assert got == "Karten hier bestellen."
        assert notes == []

    @pytest.mark.parametrize(
        ("raw", "host_fragment"),
        [
            (
                "Kontakt: https://tickets.example/form?email=info@neubach.example bitte",
                "tickets.example",
            ),
            ("Chat: https://wa.me/491711234567 oder vor Ort.", "wa.me"),
            ("WhatsApp: https://api.whatsapp.com/send?phone=491711234567", "api.whatsapp.com"),
        ],
    )
    def test_contact_url_is_replaced_whole_never_cut_in_middle(
        self, raw: str, host_fragment: str
    ) -> None:
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes)
        assert got is not None
        assert CONTACT_PLACEHOLDER in got
        assert "https://" not in got
        assert host_fragment not in got
        assert Note(code="contact_removed", record=0, field="text") in notes


class TestReview1PlainLessThanBeforeTagName:
    """L1: plain text with '<' followed by a tag name without '>' keeps the rest of the text."""

    @pytest.mark.parametrize(
        "raw",
        [
            "Alter <b 6 Jahre, danach viel Text\n\nAbsatz 2",
            "Hinweis <a und mehr Text\n\nZweiter Absatz",
            "Formel <script und weitere Infos",
        ],
    )
    def test_plain_less_than_letter_keeps_the_rest(self, raw: str) -> None:
        notes: list[Note] = []
        got = clean_event_text(raw, record_idx=0, notes=notes, is_html=False)
        assert got == raw
        assert notes == []


class TestReview1HostileMarkupLinearTime:
    """L4: hostile nested markup and unclosed mailto links finish well within a short bound."""

    def test_60kb_nested_tags_finishes_in_linear_time(self) -> None:
        nested = "<" * 20_000 + "b>" * 20_000 + "Ende"
        t0 = time.monotonic()
        got = clean_event_text(nested, record_idx=0, notes=[])
        elapsed = time.monotonic() - t0
        assert got == "Ende"
        assert elapsed < 2.0, f"60 KB nested markup took {elapsed:.2f} s (limit 2.0 s)"

    def test_3000_unclosed_mailto_links_finishes_in_linear_time(self) -> None:
        raw = '<a href="mailto:a@b.example">x' * 3_000
        notes: list[Note] = []
        t0 = time.monotonic()
        got = clean_event_text(raw, record_idx=0, notes=notes, is_html=True)
        elapsed = time.monotonic() - t0
        assert got is not None and CONTACT_PLACEHOLDER in got
        assert Note(code="contact_removed", record=0, field="text") in notes
        assert elapsed < 2.0, f"3,000 unclosed mailto links took {elapsed:.2f} s (limit 2.0 s)"
