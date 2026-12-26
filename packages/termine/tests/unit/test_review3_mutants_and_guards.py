"""Regression tests for review_3.md findings L6, L7, M1 and L4."""

from __future__ import annotations

import importlib
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from termine._release_compute import (
    ComputedReleaseRows,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
)
from termine.ics_verify import IcsVerificationError
from termine.publish import build_published_files, publish_release
from termine.upload import LocalFolderUploader

from .test_publish_joins import (
    ARS,
    BERLIN,
    PORTAL_SITE,
    T0,
    computed_to_published,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit


def test_verification_catches_broken_row_to_ics_status_mapping(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L6: read-back verification must compare parsed .ics against PublishedDateRow, not just IcsEventSpec."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("84000000-0000-5000-8000-000000000001")

    ev = RawEventRow(
        1,
        pub_id,
        "Abgesagte Lesung",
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
        "https://club.neubach.example/lesung",
    )
    occ = RawOccurrenceRow(
        1,
        1,
        date(2027, 4, 1),
        time(18, 0),
        date(2027, 4, 1),
        datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN),
        None,
        None,
        "withdrawn",
        None,
        None,
    )
    comp = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": club},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub = computed_to_published(comp, label="2026-12-26.1", released_at=T0, release_id=1)

    publish_mod = importlib.import_module("termine.publish")
    monkeypatch.setattr(publish_mod, "ical_status_for_occurrence", lambda _status: "CONFIRMED")

    with pytest.raises(IcsVerificationError, match=r"status|mismatch|CANCELLED"):
        build_published_files(pub, dtstamp=T0, as_of=T0)


def test_publish_probes_only_previous_release_not_all_historical_releases(tmp_path: Path) -> None:
    """L7: publish must only inspect the immediately preceding release of ars, not all history."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    club = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_old = uuid.UUID("85000000-0000-5000-8000-000000000001")

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": club},
        feeds_catalog=feeds_cat,
        events=[
            RawEventRow(
                1,
                pub_old,
                "Alter Termin",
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
                "https://club.neubach.example/old",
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
    comp_empty = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources={},
        feeds_catalog=feeds_cat,
        events=[],
        occurrences_by_event={},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={},
        last_good_by_source={},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )

    releases: list[tuple[int, str, datetime, ComputedReleaseRows]] = [
        (1, "2026-12-26.1", T0, comp1),
        (2, "2026-12-26.2", T0 + timedelta(hours=1), comp_empty),
        (3, "2026-12-26.3", T0 + timedelta(hours=2), comp_empty),
    ]

    class _HistoryFakeConn:
        def cursor(self) -> _HistoryFakeCursor:
            return _HistoryFakeCursor()

    class _HistoryFakeCursor:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _HistoryFakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _HistoryFakeCursor:
            q = " ".join(query.split())
            if "FROM published.release" in q and "release_id <> %s" in q:
                cur_rid = int(params[-1])
                older = [r for r in releases if r[0] != cur_rid]
                self._rows = [(older[-1][0],)] if older else []
            elif "FROM published.release" in q:
                rid, lbl, at, _c = releases[-1]
                self._rows = [(rid, "termine", lbl, at, "CC-BY-4.0", ARS, "Neubach", None)]
            elif "SELECT DISTINCT slug FROM published.termine_feed" in q:
                if "release_id = %s" in q:
                    rid = int(params[-1])
                    comp = next(c for r_id, *_rest, c in releases if r_id == rid)
                    self._rows = [(str(r[2]),) for r in comp.feeds]
                else:
                    cur_rid = int(params[-1])
                    self._rows = [
                        (s,)
                        for s in sorted(
                            {
                                str(r[2])
                                for r_id, *_rest, c in releases
                                if r_id != cur_rid
                                for r in c.feeds
                            }
                        )
                    ]
            elif "SELECT DISTINCT event_public_id FROM published.termine_date" in q:
                if "release_id = %s" in q:
                    rid = int(params[-1])
                    comp = next(c for r_id, *_rest, c in releases if r_id == rid)
                    self._rows = [(str(r[1]),) for r in comp.dates]
                else:
                    cur_rid = int(params[-1])
                    self._rows = [
                        (p,)
                        for p in sorted(
                            {
                                str(r[1])
                                for r_id, *_rest, c in releases
                                if r_id != cur_rid
                                for r in c.dates
                            }
                        )
                    ]
            elif "SELECT DISTINCT joined_public_id FROM published.termine_redirect" in q:
                if "release_id = %s" in q:
                    rid = int(params[-1])
                    comp = next(c for r_id, *_rest, c in releases if r_id == rid)
                    self._rows = [(str(r[1]),) for r in comp.redirects]
                else:
                    cur_rid = int(params[-1])
                    self._rows = [
                        (p,)
                        for p in sorted(
                            {
                                str(r[1])
                                for r_id, *_rest, c in releases
                                if r_id != cur_rid
                                for r in c.redirects
                            }
                        )
                    ]
            elif "FROM published.termine_date" in q and "WHERE release_id = %s" in q:
                self._rows = list(
                    next(c for r_id, *_rest, c in releases if r_id == int(params[0])).dates
                )
            elif "FROM published.termine_feed_tombstone" in q and "WHERE release_id = %s" in q:
                self._rows = list(
                    next(c for r_id, *_rest, c in releases if r_id == int(params[0])).tombstones
                )
            elif "FROM published.termine_feed" in q and "WHERE release_id = %s" in q:
                self._rows = list(
                    next(c for r_id, *_rest, c in releases if r_id == int(params[0])).feeds
                )
            elif "FROM published.termine_source" in q and "WHERE release_id = %s" in q:
                self._rows = list(
                    next(c for r_id, *_rest, c in releases if r_id == int(params[0])).sources
                )
            elif "FROM published.termine_redirect" in q and "WHERE release_id = %s" in q:
                self._rows = list(
                    next(c for r_id, *_rest, c in releases if r_id == int(params[0])).redirects
                )
            else:
                msg = f"Unexpected SQL: {q}"
                raise AssertionError(msg)
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    class _RecordingUploader(LocalFolderUploader):
        def __init__(self, root: Path) -> None:
            super().__init__(root)
            self.read_paths: list[str] = []

        def read(self, rel_path: str) -> bytes | None:
            self.read_paths.append(rel_path)
            return super().read(rel_path)

    uploader = _RecordingUploader(tmp_path / "webroot")
    publish_release(
        _HistoryFakeConn(),  # type: ignore[arg-type]
        uploader,
        ars=ARS,
        dtstamp=T0 + timedelta(hours=2),
        as_of=T0 + timedelta(hours=2),
    )
    assert f"termin/{pub_old}.ics" not in uploader.read_paths
