"""Unit tests for the contract-scoped atomic upload interface and local-folder target."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from termine.ics import IcsEventSpec, render_ics_calendar
from termine.upload import (
    LocalFolderUploader,
    UploadScopeError,
    is_owned_feed_path,
    sync_published_files,
)

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
UUID_A = "10000000-0000-5000-8000-000000000001"
UUID_B = "20000000-0000-5000-8000-000000000002"


def _make_ics(uid_uuid: str, title: str, dtstamp: datetime) -> bytes:
    spec = IcsEventSpec(
        uid=f"{uid_uuid}@kalender.neubach.example",
        series=False,
        original_starts_on=date(2027, 3, 1),
        original_start_time=time(18, 0),
        starts_on=date(2027, 3, 1),
        starts_at=datetime(2027, 3, 1, 18, 0, tzinfo=BERLIN),
        ends_at=None,
        ends_on=None,
        status="CONFIRMED",
        sequence=0,
        last_modified=datetime(2026, 12, 25, 10, 0, tzinfo=UTC),
        summary=title,
        location=None,
        geo=None,
        categories=("vereine",),
        url=f"https://kalender.neubach.example/termin/{uid_uuid}/",
        description="Quelle: Verein (https://verein.neubach.example/)",
    )
    return render_ics_calendar(
        cal_name="Alles",
        domain="kalender.neubach.example",
        events=[spec],
        dtstamp=dtstamp,
    )


def test_owned_feed_path_boundary() -> None:
    """Only contract feed paths are owned; page, .htaccess and traversal paths are refused."""
    assert is_owned_feed_path("abo/alles.ics")
    assert is_owned_feed_path("abo/bad-malente-gremsmuehlen.xml")
    assert is_owned_feed_path(f"termin/{UUID_A}.ics")
    assert is_owned_feed_path("api/v1/dates.json")
    assert is_owned_feed_path("api/v1/feeds.json")
    assert is_owned_feed_path("api/v1/sources.json")

    for forbidden in (
        ".htaccess",
        "index.html",
        "robots.txt",
        f"termin/{UUID_A}/index.html",
        "termin/not-a-uuid.ics",
        "abo/alles.html",
        "abo/bad_underscore.ics",
        "api/v1/other.json",
        "../outside.ics",
        "abo/../index.html",
    ):
        assert not is_owned_feed_path(forbidden), f"unexpectedly allowed: {forbidden}"


def test_local_folder_upload_beside_page_skips_unchanged_and_never_deletes_foreign_files(
    tmp_path: Path,
) -> None:
    """Req 6 & 8: atomic upload beside a built page; second unchanged run writes nothing; foreign files survive."""
    webroot = tmp_path / "webroot"
    state_path = tmp_path / "state" / "upload-state.json"

    # Pre-populate webroot with page files and foreign files inside abo/ and termin/.
    page_files = {
        ".htaccess": b"RewriteEngine On\n",
        "index.html": b"<!doctype html><title>Kalender</title>\n",
        f"termin/{UUID_A}/index.html": b"<!doctype html><title>Event A</title>\n",
        "_astro/app.js": b"console.log('ok');\n",
        "abo/custom-notice.txt": b"foreign file in abo\n",
        "termin/00000000-0000-5000-8000-000000000099.ics": b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n",
    }
    for rel, content in page_files.items():
        p = webroot / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)

    uploader = LocalFolderUploader(webroot)
    t1 = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 26, 14, 0, tzinfo=UTC)

    run1_files = {
        "abo/alles.ics": _make_ics(UUID_A, "Treffen", t1),
        "abo/alles.xml": b"<rss version='2.0'><channel/></rss>\n",
        f"termin/{UUID_A}.ics": _make_ics(UUID_A, "Treffen", t1),
        f"termin/{UUID_B}.ics": _make_ics(UUID_B, "Zweiter Termin", t1),
        "api/v1/dates.json": json.dumps(
            {"written_at": t1.isoformat(), "licence": "CC-BY-4.0", "dates": []}
        ).encode("utf-8"),
        "api/v1/feeds.json": json.dumps({"written_at": t1.isoformat(), "feeds": []}).encode(
            "utf-8"
        ),
        "api/v1/sources.json": json.dumps({"written_at": t1.isoformat(), "sources": []}).encode(
            "utf-8"
        ),
    }

    rep1 = sync_published_files(run1_files, uploader, state_path=state_path)
    assert set(rep1.uploaded) == set(run1_files)
    assert rep1.skipped == ()
    assert rep1.deleted == ()
    # No temporary files left behind.
    assert not list(webroot.rglob("*.tmp-*"))

    # Capture raw bytes + mtimes before Run 2 (only DTSTAMP and written_at differ).
    mtimes_before = {rel: (webroot / rel).stat().st_mtime_ns for rel in run1_files}
    bytes_before = {rel: (webroot / rel).read_bytes() for rel in run1_files}

    run2_files = {
        "abo/alles.ics": _make_ics(UUID_A, "Treffen", t2),
        "abo/alles.xml": b"<rss version='2.0'><channel/></rss>\n",
        f"termin/{UUID_A}.ics": _make_ics(UUID_A, "Treffen", t2),
        f"termin/{UUID_B}.ics": _make_ics(UUID_B, "Zweiter Termin", t2),
        "api/v1/dates.json": json.dumps(
            {"written_at": t2.isoformat(), "licence": "CC-BY-4.0", "dates": []}
        ).encode("utf-8"),
        "api/v1/feeds.json": json.dumps({"written_at": t2.isoformat(), "feeds": []}).encode(
            "utf-8"
        ),
        "api/v1/sources.json": json.dumps({"written_at": t2.isoformat(), "sources": []}).encode(
            "utf-8"
        ),
    }
    rep2 = sync_published_files(run2_files, uploader, state_path=state_path)
    assert rep2.uploaded == ()
    assert set(rep2.skipped) == set(run2_files)
    assert rep2.deleted == ()
    for rel in run1_files:
        assert (webroot / rel).stat().st_mtime_ns == mtimes_before[rel]
        assert (webroot / rel).read_bytes() == bytes_before[rel]

    # Run 3: UUID_B disappears (e.g. source release taken back), UUID_A title changes.
    run3_files = {
        "abo/alles.ics": _make_ics(UUID_A, "Treffen (geändert)", t2),
        "abo/alles.xml": b"<rss version='2.0'><channel/></rss>\n",
        f"termin/{UUID_A}.ics": _make_ics(UUID_A, "Treffen (geändert)", t2),
        "api/v1/dates.json": json.dumps(
            {"written_at": t2.isoformat(), "licence": "CC-BY-4.0", "dates": []}
        ).encode("utf-8"),
        "api/v1/feeds.json": json.dumps({"written_at": t2.isoformat(), "feeds": []}).encode(
            "utf-8"
        ),
        "api/v1/sources.json": json.dumps({"written_at": t2.isoformat(), "sources": []}).encode(
            "utf-8"
        ),
    }
    rep3 = sync_published_files(run3_files, uploader, state_path=state_path)
    assert set(rep3.uploaded) == {"abo/alles.ics", f"termin/{UUID_A}.ics"}
    assert rep3.deleted == (f"termin/{UUID_B}.ics",)
    assert not (webroot / f"termin/{UUID_B}.ics").exists()

    # Every page file and foreign file inside abo/ and termin/ is completely untouched.
    for rel, content in page_files.items():
        assert (webroot / rel).read_bytes() == content


def test_upload_refuses_out_of_scope_path_before_writing_anything(tmp_path: Path) -> None:
    """Any path outside contract scope fails before touching the target folder."""
    uploader = LocalFolderUploader(tmp_path / "webroot")
    with pytest.raises(UploadScopeError):
        sync_published_files(
            {
                "abo/alles.xml": b"<rss/>",
                ".htaccess": b"bad",
            },
            uploader,
        )
    assert not (tmp_path / "webroot").exists()


def test_local_folder_uploader_refuses_symlinks_before_resolving(tmp_path: Path) -> None:
    """L1: a planted symlink inside an owned path must raise UploadScopeError, never overwrite page files."""
    webroot = tmp_path / "webroot"
    (webroot / "abo").mkdir(parents=True)
    index_html = webroot / "index.html"
    index_html.write_bytes(b"<!doctype html><title>Page</title>\n")
    link_file = webroot / "abo" / "alles.ics"
    link_file.symlink_to(index_html)

    uploader = LocalFolderUploader(webroot)
    with pytest.raises(UploadScopeError, match="symlink"):
        uploader.put_atomic("abo/alles.ics", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
    with pytest.raises(UploadScopeError, match="symlink"):
        uploader.read("abo/alles.ics")
    with pytest.raises(UploadScopeError, match="symlink"):
        uploader.delete("abo/alles.ics")
    assert index_html.read_bytes() == b"<!doctype html><title>Page</title>\n"

    # A symlinked owned directory (e.g. termin -> outside dir) must also be refused.
    outside = tmp_path / "outside"
    outside.mkdir()
    (webroot / "termin").symlink_to(outside)
    with pytest.raises(UploadScopeError, match="symlink"):
        uploader.put_atomic(f"termin/{UUID_A}.ics", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")
    assert not (outside / f"{UUID_A}.ics").exists()
