"""Unit tests for sandboxed reading via ``malenter.intake`` and ``malenter.sandbox``."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from event_feeds import Quirks, reading_from_json
from malenter import sandbox
from malenter.instance import AreaConfig, InstanceConfig
from malenter.sandbox import SandboxUnavailableError
from termine.fetch_state import FetchRecord, write_fetch_record
from termine.load import load_readings_folder
from termine.read import read_fetched_folder

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]


def _fake_instance(root: Path) -> InstanceConfig:
    return InstanceConfig(
        root=root,
        area=AreaConfig(ars="990550028028", name="Neubach", level="municipality"),
    )


def test_read_fetched_folder_reads_ical_and_rss_with_quirks_through_sandbox(
    tmp_path: Path,
    termine_helpers: Any,
    make_termine_db: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Req 4: event_feeds runs through malenter.intake + sandbox with [quirks] and [rss]; bad files keep last good dates."""
    # Allow running inside bwrap if available, or through the real worker subprocess if not.
    ok_bwrap, _ = sandbox.bwrap_available()
    if not ok_bwrap:
        monkeypatch.setattr(sandbox, "_find_bwrap", lambda: "fake-bwrap")
        monkeypatch.setattr(
            sandbox,
            "build_bwrap_command",
            lambda input_path, inner_command, **_kw: (list(inner_command), str(input_path)),
        )

    fetched_dir = tmp_path / "fetched"
    fetched_dir.mkdir()
    readings_dir = tmp_path / "readings"
    t1 = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    ics_bytes = (
        b"BEGIN:VCALENDAR\r\n"
        b"VERSION:2.0\r\n"
        b"BEGIN:VEVENT\r\n"
        b"UID:c-1\r\n"
        b"DTSTART;TZID=Europe/Berlin:20270510T180000\r\n"
        b"DTEND;TZID=Europe/Berlin:20270510T220000\r\n"
        b"SUMMARY:ENTF\xc3\x84LLT - Sitzung\r\n"
        b"END:VEVENT\r\n"
        b"END:VCALENDAR\r\n"
    )
    (fetched_dir / "club.ics").write_bytes(ics_bytes)
    write_fetch_record(
        fetched_dir,
        FetchRecord(
            source_id="club",
            fetched_at=t1,
            address="https://club.neubach.example/cal.ics",
            sha256=hashlib.sha256(ics_bytes).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="club.ics",
        ),
    )

    rss_bytes = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<rss version="2.0"><channel><title>Club</title>'
        b"<item><title>12.05.2027 19:00 - Vereinsabend</title>"
        b"<link>https://rss.neubach.example/1</link></item>"
        b"</channel></rss>"
    )
    (fetched_dir / "rss_club.rss").write_bytes(rss_bytes)
    write_fetch_record(
        fetched_dir,
        FetchRecord(
            source_id="rss_club",
            fetched_at=t1,
            address="https://rss.neubach.example/feed.rss",
            sha256=hashlib.sha256(rss_bytes).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="rss_club.rss",
        ),
    )

    club_src = replace(
        termine_helpers.make_source("club", fmt="ical"),
        quirks=Quirks(ignore_end=True, cancelled_prefixes=("ENTFÄLLT - ",)),
    )
    rss_src = replace(
        termine_helpers.make_source("rss_club", fmt="rss"),
        rss_title_pattern=r"^(?P<date>\d{2}\.\d{2}\.\d{4}) (?P<start>\d{2}:\d{2}) - (?P<title>.+)$",
    )
    sources = {"club": club_src, "rss_club": rss_src}

    res1 = read_fetched_folder(
        fetched_dir, readings_dir, instance=_fake_instance(tmp_path), sources=sources
    )
    assert {o.source_id: o.state for o in res1.outcomes} == {"club": "ok", "rss_club": "ok"}

    club_reading = reading_from_json((readings_dir / "club.json").read_text(encoding="utf-8"))
    assert len(club_reading.records) == 1
    assert club_reading.records[0].status == "cancelled"
    assert club_reading.records[0].end is None  # ignore_end applied
    assert club_reading.records[0].title == "Sitzung"

    rss_reading = reading_from_json((readings_dir / "rss_club.json").read_text(encoding="utf-8"))
    assert len(rss_reading.records) == 1
    assert rss_reading.records[0].title == "Vereinsabend"

    # Load into DB -> good dates stored.
    db = make_termine_db()
    load_reports1 = load_readings_folder(db, readings_dir, sources=sources)
    assert all(not r.held for r in load_reports1)
    snap_after_good = db.snapshot_tables()

    # Round 2: RSS delivers forbidden <!DOCTYPE (caught by malenter.intake!), iCal delivers corrupt binary.
    fetched_dir2 = tmp_path / "fetched2"
    fetched_dir2.mkdir()
    readings_dir2 = tmp_path / "readings2"
    t2 = datetime(2026, 12, 26, 18, 0, tzinfo=UTC)

    bad_rss = b'<!DOCTYPE rss [<!ENTITY x "1">]><rss version="2.0"><channel/></rss>'
    (fetched_dir2 / "rss_club.rss").write_bytes(bad_rss)
    write_fetch_record(
        fetched_dir2,
        FetchRecord(
            source_id="rss_club",
            fetched_at=t2,
            address="https://rss.neubach.example/feed.rss",
            sha256=hashlib.sha256(bad_rss).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="rss_club.rss",
        ),
    )

    bad_ics = b"%PDF-1.7\nnot a calendar\n"
    (fetched_dir2 / "club.ics").write_bytes(bad_ics)
    write_fetch_record(
        fetched_dir2,
        FetchRecord(
            source_id="club",
            fetched_at=t2,
            address="https://club.neubach.example/cal.ics",
            sha256=hashlib.sha256(bad_ics).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="club.ics",
        ),
    )

    res2 = read_fetched_folder(
        fetched_dir2, readings_dir2, instance=_fake_instance(tmp_path), sources=sources
    )
    assert {o.source_id: o.state for o in res2.outcomes} == {
        "club": "unreadable",
        "rss_club": "unreadable",
    }
    assert all(o.note == "refused by safe intake" for o in res2.outcomes)

    # Loading the unreadable readings holds both and preserves the last good dates unchanged.
    load_reports2 = load_readings_folder(db, readings_dir2, sources=sources)
    assert all(r.held and r.state == "unreadable" for r in load_reports2)
    assert db.snapshot_tables() == snap_after_good


def test_read_propagates_sandbox_unavailable(
    tmp_path: Path,
    termine_helpers: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing bubblewrap fails the read step loudly instead of silently marking unreadable."""
    fetched_dir = tmp_path / "fetched"
    fetched_dir.mkdir()
    ics = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"
    (fetched_dir / "club.ics").write_bytes(ics)
    write_fetch_record(
        fetched_dir,
        FetchRecord(
            source_id="club",
            fetched_at=datetime(2026, 12, 26, 12, 0, tzinfo=UTC),
            address="https://club.neubach.example/cal.ics",
            sha256=hashlib.sha256(ics).hexdigest(),
            state="ok",
            http_status=200,
            etag=None,
            last_modified=None,
            file="club.ics",
        ),
    )
    sources = {"club": termine_helpers.make_source("club", fmt="ical")}
    monkeypatch.setattr(sandbox, "_find_bwrap", lambda: None)
    with pytest.raises(SandboxUnavailableError):
        read_fetched_folder(
            fetched_dir, tmp_path / "readings", instance=_fake_instance(tmp_path), sources=sources
        )
