"""Unit tests for RFC 5545 serialization, byte folding, dual-parser verification, licences and RSS."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

import pytest

from termine.ics import (
    MAX_LINE_OCTETS,
    IcsEventSpec,
    SourceAttribution,
    build_event_description,
    fold_ical_line,
    ical_status_for_occurrence,
    render_ics_calendar,
    strip_dtstamp,
)
from termine.ics_verify import (
    IcsVerificationError,
    parse_with_icalendar,
    parse_with_wire_parser,
    verify_ics_bytes,
)
from termine.licences import format_licence_notice, licence_requires_notice, resolve_event_licence
from termine.rss import RssDateItem, render_feed_rss

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")


def _sample_spec(**overrides: object) -> IcsEventSpec:
    defaults: dict[str, object] = {
        "uid": "10000000-0000-5000-8000-000000000001@kalender.neubach.example",
        "series": False,
        "original_starts_on": date(2027, 2, 7),
        "original_start_time": time(10, 0),
        "starts_on": date(2027, 2, 7),
        "starts_at": datetime(2027, 2, 7, 10, 0, tzinfo=BERLIN),
        "ends_at": datetime(2027, 2, 7, 11, 30, tzinfo=BERLIN),
        "ends_on": None,
        "status": "CONFIRMED",
        "sequence": 0,
        "last_modified": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "summary": "Sonntagsgottesdienst",
        "location": "Marienkirche, Kirchweg 1, 99999 Neubach",
        "geo": (Decimal("54.170000"), Decimal("10.550000")),
        "categories": ("kirche",),
        "url": "https://kalender.neubach.example/termin/10000000-0000-5000-8000-000000000001/",
        "description": "Quelle: Kirchengemeinde Neubach (https://kirche.neubach.example/)",
    }
    defaults.update(overrides)
    return IcsEventSpec(**defaults)  # ty: ignore[invalid-argument-type]


def test_long_lines_fold_by_utf8_bytes_not_characters_and_survive_both_parsers() -> None:
    """Req 9: commas, semicolons, line breaks, umlauts and >200 chars fold by bytes and round-trip."""
    tricky_summary = (
        "Öffentliche Bürgerversammlung: Straßen, Plätze; Übergänge – "
        "Änderung der Satzung für Groß- und Kleinstädte über 200 Zeichen "
        "mit Umlauten äöüÄÖÜß, Kommas, Semikolons; und viel Zusatztext "
        "für Bürgerinnen und Bürger in Neubach-Süd"
    )
    assert len(tricky_summary) > 200
    tricky_desc = (
        "Zeile 1: Äpfel, Birnen; Nüsse & Müsli — über 75 Bytes.\n"
        "Zeile 2: Rückfragen\\Hinweis; weitere Details, öffentlich.\n"
        "Zeile 3: " + ("Übung für Bürgerinnen und Bürger; " * 8)
    )
    assert len(tricky_desc) > 250
    tricky_loc = "Bürgerhaus „Alte Mühle“, Mühlenstraße 12; Saal 2, 99999 Neubach-Östlich"

    # Place multi-byte umlauts directly across the 75-octet fold boundary.
    boundary_line = "SUMMARY:" + ("ä" * 50)
    folded_boundary = fold_ical_line(boundary_line)
    for phys in folded_boundary.split("\r\n"):
        assert len(phys.encode("utf-8")) <= MAX_LINE_OCTETS
        # Must remain strictly valid UTF-8 on every individual physical line.
        phys.encode("utf-8").decode("utf-8")
    assert len(folded_boundary.split("\r\n")) >= 2

    spec = _sample_spec(summary=tricky_summary, description=tricky_desc, location=tricky_loc)
    ics_bytes = render_ics_calendar(
        cal_name="Alles in Neubach",
        domain="kalender.neubach.example",
        events=[spec],
        dtstamp=datetime(2026, 12, 26, 9, 0, tzinfo=UTC),
    )

    # Every physical line must respect <= 75 UTF-8 octets.
    raw_lines = ics_bytes.decode("utf-8").split("\r\n")[:-1]
    assert all(len(line.encode("utf-8")) <= MAX_LINE_OCTETS for line in raw_lines)

    # Must survive both independent parsers identically.
    verify_ics_bytes(ics_bytes, [spec], path_label="abo/alles.ics")
    ical_events = parse_with_icalendar(ics_bytes)
    wire_events = parse_with_wire_parser(ics_bytes)
    assert len(ical_events) == 1
    assert len(wire_events) == 1
    for parsed in (ical_events[0], wire_events[0]):
        assert parsed.summary == tricky_summary
        assert parsed.description == tricky_desc
        assert parsed.location == tricky_loc


def test_header_fields_recurrence_id_withdrawn_sequence_and_dtstamp_strip() -> None:
    """Req 3, 4, 6: VTIMEZONE, TTL, UID/RECURRENCE-ID, withdrawn CANCELLED, DTSTAMP-free diff."""
    series_moved = _sample_spec(
        series=True,
        original_starts_on=date(2027, 2, 14),
        original_start_time=time(10, 0),
        starts_on=date(2027, 2, 14),
        starts_at=datetime(2027, 2, 14, 11, 0, tzinfo=BERLIN),
        ends_at=None,
        sequence=1,
    )
    withdrawn = _sample_spec(
        uid="20000000-0000-5000-8000-000000000002@kalender.neubach.example",
        series=False,
        starts_on=date(2027, 2, 20),
        starts_at=None,
        ends_at=None,
        ends_on=date(2027, 2, 22),
        status=ical_status_for_occurrence("withdrawn"),
        sequence=2,
        description=build_event_description(
            summary=None,
            status="withdrawn",
            source=SourceAttribution("muni", "Gemeinde Neubach", "https://muni.neubach.example/"),
        ),
    )

    ics_t1 = render_ics_calendar(
        cal_name="Veranstaltungen",
        domain="kalender.neubach.example",
        events=[series_moved, withdrawn],
        dtstamp=datetime(2026, 12, 26, 9, 0, tzinfo=UTC),
    )
    ics_t2 = render_ics_calendar(
        cal_name="Veranstaltungen",
        domain="kalender.neubach.example",
        events=[series_moved, withdrawn],
        dtstamp=datetime(2026, 12, 26, 15, 30, tzinfo=UTC),
    )

    text = ics_t1.decode("utf-8")
    assert "BEGIN:VTIMEZONE\r\n" in text
    assert "TZID:Europe/Berlin\r\n" in text
    assert "X-WR-CALNAME:Veranstaltungen\r\n" in text
    assert "REFRESH-INTERVAL;VALUE=DURATION:PT1H\r\n" in text
    assert "X-PUBLISHED-TTL:PT1H\r\n" in text
    assert "RECURRENCE-ID;TZID=Europe/Berlin:20270214T100000\r\n" in text
    assert "STATUS:CANCELLED\r\n" in text
    assert "SEQUENCE:2\r\n" in text
    assert "DTSTART;VALUE=DATE:20270220\r\n" in text
    # Inclusive 2027-02-22 maps to RFC 5545 exclusive 2027-02-23.
    assert "DTEND;VALUE=DATE:20270223\r\n" in text
    assert "Steht nicht mehr in der Quelle" in text

    verify_ics_bytes(ics_t1, [series_moved, withdrawn], path_label="abo/veranstaltungen.ics")
    # Only DTSTAMP changed between t1 and t2.
    assert ics_t1 != ics_t2
    assert strip_dtstamp(ics_t1) == strip_dtstamp(ics_t2)


def test_verification_rejects_count_start_end_or_status_difference() -> None:
    """Req 5: a single discrepancy fails verification with IcsVerificationError."""
    spec = _sample_spec()
    ics_bytes = render_ics_calendar(
        cal_name="Test",
        domain="kalender.neubach.example",
        events=[spec],
        dtstamp=datetime(2026, 12, 26, 9, 0, tzinfo=UTC),
    )

    # Wrong count
    with pytest.raises(IcsVerificationError, match="expected 0"):
        verify_ics_bytes(ics_bytes, [], path_label="abo/test.ics")

    # Wrong status
    with pytest.raises(IcsVerificationError, match="mismatch"):
        verify_ics_bytes(
            ics_bytes,
            [_sample_spec(status="CANCELLED")],
            path_label="abo/test.ics",
        )

    # Wrong start
    with pytest.raises(IcsVerificationError, match="mismatch"):
        verify_ics_bytes(
            ics_bytes,
            [_sample_spec(starts_at=datetime(2027, 2, 7, 11, 0, tzinfo=BERLIN))],
            path_label="abo/test.ics",
        )

    # Wrong end (expected None when DTEND is present)
    with pytest.raises(IcsVerificationError, match="mismatch"):
        verify_ics_bytes(
            ics_bytes,
            [_sample_spec(ends_at=None)],
            path_label="abo/test.ics",
        )

    # Overlong unfolded line fails strict wire-level byte check even if icalendar tolerates it.
    bad_line = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nSUMMARY:" + (b"x" * 100) + b"\r\nEND:VCALENDAR\r\n"
    )
    with pytest.raises(IcsVerificationError, match="75 UTF-8 octets"):
        verify_ics_bytes(bad_line, [], path_label="abo/bad.ics")


@pytest.mark.parametrize(
    ("event_lic", "source_lic", "expected_row_lic", "needs_notice"),
    [
        # Licences of docs/research/calendar-2026-12.md:
        # Tourist office: 27 CC-BY-SA-4.0, 1 CC-BY-NC-ND-4.0, 1 without
        ("CC-BY-SA-4.0", None, "CC-BY-SA-4.0", True),
        ("CC-BY-NC-ND-4.0", None, "CC-BY-NC-ND-4.0", True),
        (None, None, None, False),
        (None, "none stated", None, False),
        (None, "per-item", None, False),
        # Other open-data licences named across the research notes:
        (None, "CC-BY-4.0", "CC-BY-4.0", True),
        (None, "DL-DE-BY-2.0", "DL-DE-BY-2.0", True),
        (None, "ODbL-1.0", "ODbL-1.0", True),
        (None, "CC0-1.0", "CC0-1.0", False),
        # Item-level CC-BY-SA overrides a CC-BY-4.0 source/dataset licence.
        ("CC-BY-SA-4.0", "CC-BY-4.0", "CC-BY-SA-4.0", True),
    ],
)
def test_licences_from_research_note_propagate_correctly(
    event_lic: str | None,
    source_lic: str | None,
    expected_row_lic: str | None,
    needs_notice: bool,
) -> None:
    """Req 7: every licence from the research note is handled; CC-BY-SA never gets CC-BY-4.0."""
    resolved = resolve_event_licence(event_lic, source_lic)
    assert resolved == expected_row_lic
    assert licence_requires_notice(resolved) is needs_notice

    desc = build_event_description(
        summary=None,
        status="confirmed",
        source=SourceAttribution(
            "tourism", "Tourismus Neubach", "https://tourism.neubach.example/"
        ),
        licence=resolved,
    )
    if needs_notice:
        assert resolved is not None
        assert format_licence_notice(resolved) in desc
        assert resolved in desc
        if resolved == "CC-BY-SA-4.0":
            assert "CC-BY-4.0" not in desc
    else:
        assert "Lizenz / Licence:" not in desc


def test_rss_includes_only_last_30_days_and_is_deterministic() -> None:
    """Req 3 & 6: RSS holds additions/changes of the last 30 days and stays byte-identical."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    recent_item = RssDateItem(
        event_public_id="10000000-0000-5000-8000-000000000001",
        slot_key="2027-01-10T18:00:00",
        title="Neujahrskonzert",
        summary=None,
        starts_on=date(2027, 1, 10),
        starts_at=datetime(2027, 1, 10, 18, 0, tzinfo=BERLIN),
        ends_at=datetime(2027, 1, 10, 20, 0, tzinfo=BERLIN),
        ends_on=None,
        status="confirmed",
        place_name="Bürgerhaus",
        place_address="Hauptstr. 1, Neubach",
        category="veranstaltungen",
        source=SourceAttribution(
            "tourism", "Tourismus Neubach", "https://tourism.neubach.example/1"
        ),
        further_sources=(
            SourceAttribution("club", "Kulturverein Neubach", "https://club.neubach.example/1"),
        ),
        licence="CC-BY-SA-4.0",
        sequence=1,
        updated_at=now - timedelta(days=5),
    )
    old_item = RssDateItem(
        event_public_id="20000000-0000-5000-8000-000000000002",
        slot_key="2027-02-01",
        title="Alter Eintrag",
        summary=None,
        starts_on=date(2027, 2, 1),
        starts_at=None,
        ends_at=None,
        ends_on=None,
        status="confirmed",
        place_name=None,
        place_address=None,
        category="veranstaltungen",
        source=SourceAttribution("club", "Kulturverein Neubach", "https://club.neubach.example/2"),
        further_sources=(),
        licence=None,
        sequence=0,
        updated_at=now - timedelta(days=45),
    )

    xml_1 = render_feed_rss(
        slug="veranstaltungen",
        title="Veranstaltungen",
        description="Kultur und Feste.",
        portal_site="https://kalender.neubach.example",
        items=[recent_item, old_item],
        as_of=now,
    )
    xml_2 = render_feed_rss(
        slug="veranstaltungen",
        title="Veranstaltungen",
        description="Kultur und Feste.",
        portal_site="https://kalender.neubach.example",
        items=[recent_item, old_item],
        as_of=now,
    )
    assert xml_1 == xml_2

    root = ET.fromstring(xml_1)
    channel = root.find("channel")
    assert channel is not None
    items = channel.findall("item")
    assert len(items) == 1
    desc_text = items[0].findtext("description") or ""
    assert "Neujahrskonzert" in (items[0].findtext("title") or "")
    assert "Tourismus Neubach" in desc_text
    assert "Kulturverein Neubach" in desc_text
    assert "CC-BY-SA-4.0" in desc_text
