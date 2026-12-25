"""Unit tests for fetch states, SHA-256 verification (Req 3), and CLI (Req 16)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from event_feeds import (
    FetchMeta,
    HashMismatchError,
    read_bytes,
    read_file,
    reading_from_json,
)
from event_feeds.__main__ import main

FETCHED = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
ADDR = "https://neubach.example/feed.ics"


@pytest.mark.unit
class TestFetchStatesAndCli:
    """Refused/unreachable fetches skip file access; sha256 mismatch errors; CLI calls read_file."""

    def test_refused_and_unreachable_do_not_open_file(self, tmp_path: Path) -> None:
        missing = tmp_path / "does_not_exist.ics"
        for state in ("refused", "unreachable"):
            reading = read_bytes(
                None,
                fetch=FetchMeta(fetched_at=FETCHED, address=ADDR, sha256=None, fetch_state=state),
                fmt="ical",
            )
            assert reading.state == state
            assert reading.records == ()

            raw_json = read_file(
                str(missing),
                {"fetched_at": FETCHED.isoformat(), "address": ADDR, "state": state},
                "ical",
            )
            decoded = reading_from_json(raw_json)
            assert decoded.state == state
            assert decoded.records == ()

    def test_sha256_mismatch_raises_error(self) -> None:
        ics = b"BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\n"
        with pytest.raises(HashMismatchError):
            read_bytes(
                ics,
                fetch=FetchMeta(fetched_at=FETCHED, address=ADDR, sha256="0" * 64),
                fmt="ical",
            )

    def test_cli_read_prints_validated_json_and_passes_options(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ics = (
            b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:cli-1\n"
            b"SUMMARY:ENTF\xc3\x84LLT - Town Walk\n"
            b"DTSTART:20270215T100000Z\nDTEND:20270215T120000Z\n"
            b"END:VEVENT\nEND:VCALENDAR\n"
        )
        file_path = tmp_path / "walk.ics"
        file_path.write_bytes(ics)
        digest = hashlib.sha256(ics).hexdigest()

        exit_code = main(
            [
                "read",
                str(file_path),
                "--format",
                "ical",
                "--zone",
                "Europe/Berlin",
                "--ignore-end",
                "--cancelled-prefix",
                "ENTFÄLLT - ",
                "--fetched-at",
                FETCHED.isoformat(),
                "--address",
                ADDR,
                "--sha256",
                digest,
            ]
        )
        assert exit_code == 0
        out = capsys.readouterr().out
        reading = reading_from_json(out)
        assert reading.state == "ok"
        assert reading.records[0].title == "Town Walk"
        assert reading.records[0].status == "cancelled"
        assert reading.records[0].end is None

    def test_cli_reports_errors_safely_on_stderr(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        marker = "CLI_SECRET_MARKER_42"
        bad = tmp_path / "page.html"
        bad.write_text(f"<html>{marker}</html>", encoding="utf-8")

        exit_code = main(["read", str(bad), "--format", "page"])
        assert exit_code == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "page" in captured.err
        assert marker not in captured.err
