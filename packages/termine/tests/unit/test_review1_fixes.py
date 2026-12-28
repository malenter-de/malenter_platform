"""Regression tests reproducing findings from review_1.md."""

from __future__ import annotations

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
)

from .test_publish_joins import (
    ARS,
    BERLIN,
    PORTAL_SITE,
    T0,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit


class _FakePublishedConnection:
    """Minimal psycopg-compatible fake connection holding ``published.*`` releases."""

    def __init__(self, releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]]) -> None:
        self._releases = releases

    def __enter__(self) -> _FakePublishedConnection:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def cursor(self) -> _FakePublishedCursor:
        return _FakePublishedCursor(self._releases)


class _FakePublishedCursor:
    def __init__(self, releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]]) -> None:
        self._releases = releases
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakePublishedCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakePublishedCursor:
        q = " ".join(query.split())
        if "FROM published.release" in q and "ORDER BY released_at DESC" in q:
            ds_id = str(params[0])
            if ds_id != "termine" or not self._releases:
                self._rows = []
            else:
                rel_id, label, rel_at, ars, _comp = self._releases[-1]
                self._rows = [(rel_id, "termine", label, rel_at, "CC-BY-4.0", ars, "Neubach", None)]
        elif "FROM published.termine_date" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.dates)
        elif "FROM published.termine_feed_tombstone" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.tombstones)
        elif "FROM published.termine_feed" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.feeds)
        elif "FROM published.termine_source" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.sources)
        elif "FROM published.termine_redirect" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.redirects)
        elif "FROM published.termine_text" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.texts)
        elif "FROM published.termine_tag" in q and "WHERE release_id = %s" in q:
            rel_id = int(params[0])
            comp = next(c for rid, *_rest, c in self._releases if rid == rel_id)
            self._rows = list(comp.tags)
        elif "SELECT DISTINCT slug FROM published.termine_feed" in q:
            ars, cur_rel = str(params[0]), int(params[1])
            slugs = sorted(
                {
                    str(r[2])
                    for rid, _lbl, _at, r_ars, comp in self._releases
                    if rid != cur_rel and r_ars == ars
                    for r in comp.feeds
                }
            )
            self._rows = [(s,) for s in slugs]
        elif "SELECT DISTINCT event_public_id FROM published.termine_date" in q:
            ars, cur_rel = str(params[0]), int(params[1])
            pubs = sorted(
                {
                    str(r[1])
                    for rid, _lbl, _at, r_ars, comp in self._releases
                    if rid != cur_rel and r_ars == ars
                    for r in comp.dates
                }
            )
            self._rows = [(p,) for p in pubs]
        elif "SELECT DISTINCT joined_public_id FROM published.termine_redirect" in q:
            ars, cur_rel = str(params[0]), int(params[1])
            pubs = sorted(
                {
                    str(r[1])
                    for rid, _lbl, _at, r_ars, comp in self._releases
                    if rid != cur_rel and r_ars == ars
                    for r in comp.redirects
                }
            )
            self._rows = [(p,) for p in pubs]
        else:
            msg = f"Unexpected SQL in fake published cursor: {q}"
            raise AssertionError(msg)
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


def test_cli_publish_without_state_deletes_retracted_source_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """M1: default `termine publish --out <dir>` without --state removes retracted files."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("tourism", "Tourismus Neubach", default_category="veranstaltungen")
    pub_id = uuid.UUID("55555555-5555-5000-8000-000000000011")

    events = [
        RawEventRow(
            1,
            pub_id,
            "Sommerkonzert",
            None,
            "veranstaltungen",
            None,
            "feed",
            False,
            None,
            (),
            None,
            T0,
            None,
            "tourism",
            "https://tourism.neubach.example/1",
        )
    ]
    occs = {
        1: [
            RawOccurrenceRow(
                101,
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
    }

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"tourism": src},
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={"tourism": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources={},
        feeds_catalog=feeds_cat,
        events=events,
        occurrences_by_event=occs,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )

    webroot = tmp_path / "webroot"
    webroot.mkdir()
    (webroot / "index.html").write_text("<html>page</html>", encoding="utf-8")
    foreign_ics = webroot / "termin" / "00000000-0000-5000-8000-000000000099.ics"
    foreign_ics.parent.mkdir(parents=True)
    foreign_ics.write_bytes(b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n")

    releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]] = [
        (1, "2026-12-26.1", T0, ARS, comp1)
    ]
    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(cli.db, "psycopg_url", lambda url: url)
    monkeypatch.setattr(cli.psycopg, "connect", lambda _url: _FakePublishedConnection(releases))

    # Run 1: default CLI invocation without --state.
    rc1 = cli.main(["publish", "--out", str(webroot), "--as-of", T0.isoformat()])
    assert rc1 == 0
    assert (webroot / f"termin/{pub_id}.ics").is_file()
    capsys.readouterr()

    # Run 2: source retracted in release 2; default CLI invocation without --state deletes its .ics.
    releases.append((2, "2026-12-26.2", T0 + timedelta(hours=1), ARS, comp2))
    rc2 = cli.main(
        ["publish", "--out", str(webroot), "--as-of", (T0 + timedelta(hours=1)).isoformat()]
    )
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "deleted=1" in out2
    assert not (webroot / f"termin/{pub_id}.ics").exists()
    assert (webroot / "index.html").read_text(encoding="utf-8") == "<html>page</html>"
    assert foreign_ics.is_file()

    # Run 3: repeating without changes deletes nothing further.
    rc3 = cli.main(
        ["publish", "--out", str(webroot), "--as-of", (T0 + timedelta(hours=2)).isoformat()]
    )
    assert rc3 == 0
    out3 = capsys.readouterr().out
    assert "uploaded=0" in out3
    assert "deleted=0" in out3
