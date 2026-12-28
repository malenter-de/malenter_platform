"""Regression tests for review_1.md findings M2, L2 and L6 (SEQUENCE progression and ars scoping)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from malenter.instance import AreaConfig, InstanceConfig
from termine._release_compute import RawEventRow, RawOccurrenceRow, compute_published_rows
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files
from termine.release import _build_release_spec, _ReleasePreState

from .test_publish_joins import (
    ARS,
    BERLIN,
    DOMAIN,
    PORTAL_SITE,
    T0,
    _extract_prior_state,
    computed_to_published,
    make_test_feeds_catalog,
    make_test_source,
)

pytestmark = pytest.mark.unit


def test_sequence_progression_for_unchanged_withdrawn_moved_and_restored(tmp_path: Path) -> None:
    """M2: SEQUENCE stays flat when unchanged and rises on withdrawal, restoration and move."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("55555555-5555-5000-8000-000000000022")
    ev = RawEventRow(
        1,
        pub_id,
        "Lesung",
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

    def run_step(history: list[Any], occ: RawOccurrenceRow, step: int) -> tuple[int, str, str]:
        p_dates, p_tombs, max_seq, f_hist = _extract_prior_state(history)
        ts = T0 + timedelta(hours=step)
        comp = compute_published_rows(
            ars=ARS,
            portal_site=PORTAL_SITE,
            as_of=ts,
            zone="Europe/Berlin",
            released_sources={"club": src},
            feeds_catalog=feeds_cat,
            events=[ev],
            occurrences_by_event={1: [occ]},
            places_by_id={},
            occurrence_places={},
            joined_by_leader_pub={pub_id: ()},
            last_good_by_source={"club": ts},
            prior_dates=p_dates,
            prior_tombstones=p_tombs,
            prior_max_sequence=max_seq,
            prior_feeds_history=f_hist,
        )
        pub = computed_to_published(
            comp, label=f"2026-12-26.{step}", released_at=ts, release_id=step
        )
        bundle = build_published_files(pub, dtstamp=ts, as_of=ts)
        history.append(pub)
        parsed = parse_with_icalendar(bundle.files["abo/vereine.ics"])
        assert len(parsed) == 1
        return (parsed[0].sequence, parsed[0].status, parsed[0].uid)

    history: list[Any] = []
    occ_orig = RawOccurrenceRow(
        201,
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
    occ_withdrawn = RawOccurrenceRow(
        201,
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
    occ_moved = RawOccurrenceRow(
        201,
        1,
        date(2027, 4, 1),
        time(18, 0),
        date(2027, 4, 1),
        datetime(2027, 4, 1, 19, 30, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        T0 + timedelta(hours=3),
        {"starts_at": "2027-04-01T18:00:00+02:00"},
    )

    uid_expected = f"{pub_id}-20270401T180000@{DOMAIN}"
    assert run_step(history, occ_orig, 1) == (0, "CONFIRMED", uid_expected)
    assert run_step(history, occ_orig, 2) == (0, "CONFIRMED", uid_expected)
    assert run_step(history, occ_withdrawn, 3) == (1, "CANCELLED", uid_expected)
    assert run_step(history, occ_moved, 4) == (2, "CONFIRMED", uid_expected)
    assert run_step(history, occ_moved, 5) == (2, "CONFIRMED", uid_expected)


def test_date_is_unchanged_when_its_event_gains_a_second_date(tmp_path: Path) -> None:
    """A date does not change when its event becomes a series: no new SEQUENCE, no RSS item."""
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("55555555-5555-5000-8000-000000000033")
    ev = RawEventRow(
        1,
        pub_id,
        "Stammtisch",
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
        "https://club.neubach.example/stammtisch",
    )
    occ1 = RawOccurrenceRow(
        301,
        1,
        date(2027, 4, 1),
        time(17, 0),
        date(2027, 4, 1),
        datetime(2027, 4, 1, 17, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )
    occ2 = RawOccurrenceRow(
        302,
        1,
        date(2027, 4, 8),
        time(17, 0),
        date(2027, 4, 8),
        datetime(2027, 4, 8, 17, 0, tzinfo=BERLIN),
        None,
        None,
        "confirmed",
        None,
        None,
    )

    comp1 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0,
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ1]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0},
        prior_dates={},
        prior_tombstones={},
        prior_max_sequence={},
        prior_feeds_history={},
    )
    pub1 = computed_to_published(comp1, label="2026-12-26.1", released_at=T0, release_id=1)
    assert pub1.dates[0].series is False
    assert pub1.dates[0].sequence == 0

    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state([pub1])
    comp2 = compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=T0 + timedelta(hours=1),
        zone="Europe/Berlin",
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        events=[ev],
        occurrences_by_event={1: [occ1, occ2]},
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub={pub_id: ()},
        last_good_by_source={"club": T0 + timedelta(hours=1)},
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )
    pub2 = computed_to_published(
        comp2, label="2026-12-26.2", released_at=T0 + timedelta(hours=1), release_id=2
    )
    first_after = next(d for d in pub2.dates if d.starts_on == date(2027, 4, 1))
    assert first_after.series is True
    assert first_after.sequence == 0
    assert first_after.updated_at == pub1.dates[0].updated_at


def test_prior_release_state_isolated_by_municipality_ars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """L6: release() must pick the previous release of the same municipality (ars), never another."""
    import importlib

    release_mod = importlib.import_module("termine.release")

    monkeypatch.setattr(
        release_mod,
        "get_joined_events",
        lambda _conn, **_kw: {uuid.UUID("55555555-5555-5000-8000-000000000044"): ()},
    )
    monkeypatch.setattr(release_mod, "get_occurrence_places", lambda _conn, **_kw: {})
    feeds_cat = make_test_feeds_catalog(tmp_path)
    src = make_test_source("club", "Kulturverein Neubach", default_category="vereine")
    pub_id = uuid.UUID("55555555-5555-5000-8000-000000000044")
    start_dt = datetime(2027, 4, 1, 18, 0, tzinfo=BERLIN)
    other_ars = "990999999999"
    inserted_dates: list[tuple[Any, ...]] = []

    class _MultiArsFakeConn:
        def cursor(self) -> _MultiArsFakeCursor:
            return _MultiArsFakeCursor(self)

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MultiArsFakeCursor:
            return _MultiArsFakeCursor(self).execute(query, params)

    class _MultiArsFakeCursor:
        def __init__(self, conn: _MultiArsFakeConn) -> None:
            self.connection = conn
            self._rows: list[tuple[Any, ...]] = []

        def __enter__(self) -> _MultiArsFakeCursor:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, params: tuple[Any, ...] = ()) -> _MultiArsFakeCursor:
            q = " ".join(query.split())
            if "FROM termine.event e" in q and "DISTINCT ON" in q:
                self._rows = [
                    (
                        1,
                        pub_id,
                        "Lesung",
                        None,
                        "vereine",
                        None,
                        "feed",
                        False,
                        None,
                        [],
                        None,
                        T0,
                        None,
                        "club",
                        "https://club.neubach.example/1",
                        None,
                    )
                ]
            elif "FROM termine.occurrence" in q:
                self._rows = [
                    (
                        401,
                        1,
                        date(2027, 4, 1),
                        time(18, 0),
                        date(2027, 4, 1),
                        start_dt,
                        None,
                        None,
                        "confirmed",
                        None,
                        None,
                    )
                ]
            elif "FROM termine.place" in q:
                self._rows = []
            elif "FROM termine.run" in q:
                self._rows = [(T0,)]
            elif "FROM published.release" in q:
                # Release 1 belongs to ARS (Neubach); release 2 (newer) belongs to another municipality.
                releases = [(2, other_ars), (1, ARS)]
                if "ars = %s" in q:
                    req_ars = str(params[1])
                    cur_rel = int(params[2])
                    matches = [
                        (rid,) for rid, r_ars in releases if r_ars == req_ars and rid != cur_rel
                    ]
                else:
                    cur_rel = int(params[1])
                    matches = [(rid,) for rid, _r_ars in releases if rid != cur_rel]
                self._rows = matches[:1]
            elif "FROM published.termine_date" in q and "WHERE release_id = %s" in q:
                rel_id = int(params[0])
                if rel_id == 1:
                    self._rows = [
                        (
                            str(pub_id),
                            "2027-04-01T18:00:00",
                            ["alles", "vereine"],
                            0,
                            False,
                            "Lesung",
                            None,
                            date(2027, 4, 1),
                            start_dt,
                            None,
                            None,
                            "confirmed",
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            "vereine",
                            None,
                            "https://club.neubach.example/1",
                            None,
                        )
                        if "series" in q
                        else (
                            str(pub_id),
                            "2027-04-01T18:00:00",
                            ["alles", "vereine"],
                            0,
                            "Lesung",
                            None,
                            date(2027, 4, 1),
                            start_dt,
                            None,
                            None,
                            "confirmed",
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            "vereine",
                            None,
                            "https://club.neubach.example/1",
                            None,
                        )
                    ]
                else:
                    self._rows = []
            elif (
                ("FROM published.termine_feed_tombstone" in q and "WHERE release_id = %s" in q)
                or ("FROM published.termine_text" in q and "WHERE release_id = %s" in q)
                or ("FROM published.termine_tag" in q and "WHERE release_id = %s" in q)
            ):
                self._rows = []
            elif "max(sequence)" in q and "published.termine_date" in q:
                self._rows = [(str(pub_id), "2027-04-01T18:00:00", 0)]
            elif "unnest(feeds)" in q and "published.termine_date" in q:
                self._rows = [
                    (str(pub_id), "2027-04-01T18:00:00", "alles"),
                    (str(pub_id), "2027-04-01T18:00:00", "vereine"),
                ]
            elif "FROM published.termine_feed" in q and "WHERE release_id = %s" in q:
                self._rows = [("alles",), ("vereine",)]
            elif "max(sequence)" in q and "published.termine_feed_tombstone" in q:
                self._rows = []
            else:
                msg = f"Unexpected SQL in multi-ars fake cursor: {q}"
                raise AssertionError(msg)
            return self

        def executemany(self, query: str, seq: list[tuple[Any, ...]]) -> None:
            if "INSERT INTO published.termine_date" in query:
                inserted_dates.extend(seq)

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

    inst_cfg = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(ars=ARS, name="Neubach", level="municipality"),
    )
    pre_state = _ReleasePreState(
        instance=inst_cfg,
        released_sources={"club": src},
        feeds_catalog=feeds_cat,
        portal_site=PORTAL_SITE,
        portal_domain=DOMAIN,
        as_of=T0 + timedelta(hours=2),
        zone="Europe/Berlin",
    )
    spec = _build_release_spec(as_of=T0 + timedelta(hours=2), zone="Europe/Berlin")
    assert spec.after_insert is not None
    fake_conn = _MultiArsFakeConn()
    spec.after_insert(fake_conn.cursor(), 3, {}, pre_state)  # type: ignore[arg-type]

    assert len(inserted_dates) == 1
    assert inserted_dates[0][33] == 0
