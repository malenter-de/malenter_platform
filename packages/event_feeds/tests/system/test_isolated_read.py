"""System tests running read_file and CLI in an isolated empty-env process (Req 16 & 17)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from event_feeds import FetchMeta, read_bytes, read_file, reading_from_json

FIXTURES = Path(__file__).resolve().parents[1] / "integration" / "fixtures"
FETCHED_AT = "2026-12-25T12:20:17+00:00"


@pytest.mark.system
class TestIsolatedProcessRead:
    """Req 17: read_file runs in a separate process with an empty environment."""

    @pytest.mark.parametrize(
        ("fixture_name", "fmt", "options"),
        [
            (
                "council.ics",
                "ical",
                {
                    "zone": "Europe/Berlin",
                    "quirks": {"ignore_end": True, "cancelled_prefixes": ["ENTFÄLLT - "]},
                },
            ),
            ("association.rss", "rss", {"zone": "Europe/Berlin", "quirks": {"utc_is_local": True}}),
            ("tribe_page1.json", "tribe", {"zone": "Europe/Berlin"}),
            ("tourism.json", "destination_one", {"zone": "Europe/Berlin"}),
            ("heritage.html", "jsonld", {"zone": "Europe/Berlin"}),
        ],
    )
    def test_read_file_in_empty_environment_matches_in_process_reading(
        self,
        fixture_name: str,
        fmt: str,
        options: dict[str, object],
    ) -> None:
        fixture_path = FIXTURES / fixture_name
        raw_bytes = fixture_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        address = f"https://neubach.example/fixtures/{fixture_name}"
        fetch: dict[str, object] = {
            "fetched_at": FETCHED_AT,
            "address": address,
            "sha256": digest,
            "state": "ok",
        }

        runner_code = (
            "import json, sys\n"
            "from event_feeds import read_file\n"
            "payload = json.loads(sys.stdin.read())\n"
            "out = read_file(payload['path'], payload['fetch'], payload['fmt'], payload['options'])\n"
            "sys.stdout.write(out)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", runner_code],
            input=json.dumps(
                {
                    "path": str(fixture_path),
                    "fetch": fetch,
                    "fmt": fmt,
                    "options": options,
                }
            ),
            text=True,
            capture_output=True,
            env={},
            check=False,
        )
        assert proc.returncode == 0, f"stderr={proc.stderr!r}"
        assert proc.stderr == ""

        isolated_reading = reading_from_json(proc.stdout)
        direct_reading = read_bytes(
            raw_bytes,
            fetch=FetchMeta(
                fetched_at=datetime(2026, 12, 25, 12, 20, 17, tzinfo=UTC),
                address=address,
                sha256=digest,
            ),
            fmt=fmt,
            options=options,
        )
        assert isolated_reading == direct_reading

    def test_cli_in_empty_environment_matches_read_file_exactly(self) -> None:
        fixture_path = FIXTURES / "council.ics"
        raw_bytes = fixture_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        address = "https://neubach.example/fixtures/council.ics"

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "event_feeds",
                "read",
                str(fixture_path),
                "--format",
                "ical",
                "--zone",
                "Europe/Berlin",
                "--ignore-end",
                "--cancelled-prefix",
                "ENTFÄLLT - ",
                "--fetched-at",
                FETCHED_AT,
                "--address",
                address,
                "--sha256",
                digest,
            ],
            text=True,
            capture_output=True,
            env={},
            check=False,
        )
        assert proc.returncode == 0, f"stderr={proc.stderr!r}"
        assert proc.stderr == ""

        expected_json = read_file(
            str(fixture_path),
            {
                "fetched_at": FETCHED_AT,
                "address": address,
                "sha256": digest,
                "state": "ok",
            },
            "ical",
            {
                "zone": "Europe/Berlin",
                "quirks": {
                    "utc_is_local": False,
                    "ignore_end": True,
                    "empty_page_text": "",
                    "refusal_texts": [],
                    "skip_titles": [],
                    "cancelled_prefixes": ["ENTFÄLLT - "],
                },
                "rss_title_pattern": None,
            },
        )
        assert proc.stdout.strip() == expected_json
        assert reading_from_json(proc.stdout) == reading_from_json(expected_json)
