"""Regression tests for review_2.md findings L1, L2, L3 and L6."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from termine import cli
from termine._release_compute import (
    ComputedReleaseRows,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
    format_bilingual_terms,
)
from termine.ics import render_vtimezone
from termine.licences import format_licence_notice, resolve_event_licence
from termine.sources import CalendarSource, SourceRelease, SourceTerms, load_all_calendar_sources

from .test_publish_joins import (
    ARS,
    BERLIN,
    PORTAL_SITE,
    T0,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_released_source_without_bilingual_terms_is_refused() -> None:
    """L1: a released source missing terms.note_de/note_en is refused, and checked-in sources carry both."""
    src_only_internal_note = CalendarSource(
        id="club",
        name="Kulturverein Neubach",
        homepage="https://club.neubach.example/",
        format="ical",
        address="https://club.neubach.example/cal.ics",
        lane="direct",
        every="6h",
        rank=1,
        feeds=("alles", "vereine"),
        default_category="vereine",
        terms_info=SourceTerms(
            licence="none stated",
            read_on=date(2026, 12, 25),
            note="Refuses some datacentre IPs (HTTP 403).",
            note_de=None,
            note_en=None,
        ),
        toml_path=Path("/virtual/club.toml"),
        release=SourceRelease(by="Tester", on=date(2026, 12, 25)),
    )
    with pytest.raises(ValueError, match="note_de"):
        format_bilingual_terms(src_only_internal_note)

    # Every checked-in instance calendar source must declare reader-facing note_de and note_en.
    checked_sources = 0
    for inst_dir in sorted(p for p in (REPO_ROOT / "instances").iterdir() if p.is_dir()):
        if not (inst_dir / "calendar" / "sources").is_dir():
            continue
        for src in load_all_calendar_sources(inst_dir).values():
            checked_sources += 1
            assert src.terms_info.note_de, f"{src.toml_path}: missing terms.note_de"
            assert src.terms_info.note_en, f"{src.toml_path}: missing terms.note_en"
            assert "403" not in src.terms_info.note_de
            assert "robots.txt" not in src.terms_info.note_de
    assert checked_sources >= 1


@pytest.mark.parametrize(
    ("raw_licence", "expected_spdx", "expected_url_fragment"),
    [
        ("CC-BY-SA", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        ("CC BY-SA", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        ("CC BY-SA 4.0", "CC-BY-SA-4.0", "creativecommons.org/licenses/by-sa/4.0/"),
        (
            "https://creativecommons.org/licenses/by-sa/4.0/",
            "CC-BY-SA-4.0",
            "creativecommons.org/licenses/by-sa/4.0/",
        ),
        ("CC-BY-NC-ND", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY-NC-ND", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY-NC-ND 4.0", "CC-BY-NC-ND-4.0", "creativecommons.org/licenses/by-nc-nd/4.0/"),
        ("CC BY 4.0", "CC-BY-4.0", "creativecommons.org/licenses/by/4.0/"),
        ("CC-BY", "CC-BY-4.0", "creativecommons.org/licenses/by/4.0/"),
        ("CC0", "CC0-1.0", "creativecommons.org/publicdomain/zero/1.0/"),
        ("dl-de/by-2.0", "DL-DE-BY-2.0", "govdata.de/dl-de/by-2-0"),
        ("dl-de/by-2-0", "DL-DE-BY-2.0", "govdata.de/dl-de/by-2-0"),
        ("ODbL", "ODbL-1.0", "opendatacommons.org/licenses/odbl/1-0/"),
    ],
)
def test_non_spdx_source_licence_spellings_normalize_to_spdx_with_link(
    raw_licence: str,
    expected_spdx: str,
    expected_url_fragment: str,
) -> None:
    """L6: destination.one and human licence spellings normalize to canonical SPDX IDs with links."""
    resolved = resolve_event_licence(raw_licence, None)
    assert resolved == expected_spdx
    notice = format_licence_notice(resolved)
    assert expected_spdx in notice
    assert expected_url_fragment in notice


def test_vtimezone_dtstart_matches_exact_rfc5545_pre_transition_local_time() -> None:
    """L2: VTIMEZONE DTSTART must be exact transition time expressed in TZOFFSETFROM."""
    london_lines = render_vtimezone("Europe/London", years=[2027])
    assert "DTSTART:20270328T010000" in london_lines
    assert "DTSTART:20271031T020000" in london_lines

    ny_lines = render_vtimezone("America/New_York", years=[2027])
    assert "DTSTART:20270314T020000" in ny_lines
    assert "DTSTART:20271107T020000" in ny_lines


def test_cli_publish_with_instance_selects_that_municipality_release(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L3: `termine publish --instance <dir>` selects the latest release for that ars, never another."""
    inst_dir = tmp_path / "neubach"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        f'state = "SH"\n[area]\nars = "{ARS}"\nname = "Neubach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )

    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    other_ars = "990999999999"
    pub_neubach = uuid.UUID("72000000-0000-5000-8000-000000000001")
    pub_other = uuid.UUID("72000000-0000-5000-8000-000000000002")

    comp_neubach = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[
            RawEventRow(
                1,
                pub_neubach,
                "Neubach Fest",
                None,
                "vereine",
                None,
                "feed",
                False,
                None,
                (),
                None,
                T0,
                None,
                "club",
                "https://club.neubach.example/1",
            )
        ],
        occurrences_by_event={
            1: [
                RawOccurrenceRow(
                    1,
                    1,
                    date(2027, 4, 1),
                    time(18, 0),
                    date(2027, 4, 1),
                    datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN),
                    None,
                    None,
                    "confirmed",
                    None,
                    None,
                )
            ]
        },
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    comp_other = compute_published_rows(
        ars=other_ars,
        portal_site="https://kalender.other.example",
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[
            RawEventRow(
                2,
                pub_other,
                "Fremder Termin",
                None,
                "vereine",
                None,
                "feed",
                False,
                None,
                (),
                None,
                T0 + timedelta(hours=1),
                None,
                "club",
                "https://club.other.example/2",
            )
        ],
        occurrences_by_event={
            2: [
                RawOccurrenceRow(
                    2,
                    2,
                    date(2027, 4, 2),
                    time(18, 0),
                    date(2027, 4, 2),
                    datetime(2027, 4, 2, 18, 0, tzinfo=BERLIN),
                    None,
                    None,
                    "confirmed",
                    None,
                    None,
                )
            ]
        },
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={"club": T0 + timedelta(hours=1)},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )

    releases: list[tuple[int, str, datetime, str, str, ComputedReleaseRows]] = [
        (1, "2026-12-26.1", T0, ARS, "Neubach", comp_neubach),
        (2, "2026-12-26.2", T0 + timedelta(hours=1), other_ars, "Fremddorf", comp_other),
    ]

    class _MultiArsPubConn:
        def __enter__(self) -> _MultiArsPubConn:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def cursor(self) -> _MultiArsPubCursor:
            return _MultiArsPubCursor()

    class _MultiArsPubCursor:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _MultiArsPubCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MultiArsPubCursor:
            q = " ".join(query.split())
            if "FROM published.release" in q and "ORDER BY released_at DESC" in q:
                if "ars = %s" in q:
                    req_ars = str(params[1])
                    matched = [r for r in releases if r[3] == req_ars]
                else:
                    matched = list(releases)
                if matched:
                    rid, lbl, at, r_ars, area, _c = matched[-1]
                    self._rows = [(rid, "termine", lbl, at, "CC-BY-4.0", r_ars, area, None)]
                else:
                    self._rows = []
            elif "FROM published.termine_date" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).dates)
            elif "FROM published.termine_feed_tombstone" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).tombstones)
            elif "FROM published.termine_feed" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).feeds)
            elif "FROM published.termine_source" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).sources)
            elif "FROM published.termine_redirect" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).redirects)
            elif "FROM published.termine_text" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).texts)
            elif "FROM published.termine_tag" in q and "WHERE release_id = %s" in q:
                self._rows = list(next(r[5] for r in releases if r[0] == int(params[0])).tags)
            elif "SELECT DISTINCT" in q:
                self._rows = []
            else:
                msg = f"Unexpected SQL: {q}"
                raise AssertionError(msg)
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(cli.db, "psycopg_url", lambda url: url)
    monkeypatch.setattr(cli.psycopg, "connect", lambda _url: _MultiArsPubConn())

    webroot = tmp_path / "webroot"
    rc = cli.main(
        [
            "publish",
            "--instance",
            str(inst_dir),
            "--out",
            str(webroot),
            "--as-of",
            (T0 + timedelta(hours=2)).isoformat(),
        ]
    )
    assert rc == 0
    dates_doc = json.loads((webroot / "api/v1/dates.json").read_text(encoding="utf-8"))
    titles = [d["title"] for d in dates_doc["dates"]]
    assert titles == ["Neubach Fest"]
