"""Retracted files after a skipped run, first publication in RSS, one UID per date, upload safety."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from malenter.freeze import ContractValidationError
from termine import cli, upload
from termine._match_views import JoinedEventRef
from termine._release_compute import (
    ComputedReleaseRows,
    RawEventRow,
    RawOccurrenceRow,
    compute_published_rows,
)
from termine.answers import PublishedTermineRelease
from termine.ics_verify import parse_with_icalendar
from termine.publish import build_published_files, publish_release
from termine.upload import LocalFolderUploader, load_upload_state, sync_published_files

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
from .test_review1_fixes import _FakePublishedConnection

pytestmark = pytest.mark.unit

PUB = uuid.UUID("91000000-0000-5000-8000-000000000001")
PUB_2 = uuid.UUID("91000000-0000-5000-8000-000000000002")


def _event(
    event_id: int,
    public_id: uuid.UUID,
    source: str,
    updated_at: datetime,
    *,
    category: str = "vereine",
    joined_into: int | None = None,
) -> RawEventRow:
    return RawEventRow(
        event_id,
        public_id,
        "Vereinsabend",
        None,
        category,
        None,
        "feed",
        False,
        None,
        (),
        None,
        updated_at,
        joined_into,
        source,
        f"https://{source}.neubach.example/{event_id}",
    )


def _date(
    occ_id: int,
    event_id: int,
    day: date,
    *,
    starts_at: datetime | None = None,
    status: str = "confirmed",
    changed_at: datetime | None = None,
) -> RawOccurrenceRow:
    start = starts_at or datetime.combine(day, time(19, 0), tzinfo=BERLIN)
    return RawOccurrenceRow(
        occ_id,
        event_id,
        day,
        time(19, 0),
        day,
        start,
        None,
        None,
        status,
        changed_at,
        None if changed_at is None else {"starts_on": None, "starts_at": None, "place": "Saal"},
    )


def _compute(
    tmp_path: Path,
    *,
    events: list[RawEventRow],
    dates: dict[int, list[RawOccurrenceRow]],
    as_of: datetime = T0,
    released: tuple[str, ...] = ("club",),
    joined: dict[uuid.UUID, tuple[JoinedEventRef, ...]] | None = None,
    history: list[PublishedTermineRelease] | None = None,
) -> ComputedReleaseRows:
    p_dates, p_tombs, max_seq, f_hist = _extract_prior_state(history or [])
    categories = {"club": "vereine", "tourism": "veranstaltungen"}
    return compute_published_rows(
        ars=ARS,
        portal_site=PORTAL_SITE,
        as_of=as_of,
        zone="Europe/Berlin",
        released_sources={
            sid: make_test_source(sid, f"{sid} Neubach", default_category=categories[sid])
            for sid in released
        },
        feeds_catalog=make_test_feeds_catalog(tmp_path),
        events=events,
        occurrences_by_event=dates,
        places_by_id={},
        occurrence_places={},
        joined_by_leader_pub=joined or {},
        last_good_by_source=dict.fromkeys(released, T0),
        prior_dates=p_dates,
        prior_tombstones=p_tombs,
        prior_max_sequence=max_seq,
        prior_feeds_history=f_hist,
    )


def _published(
    computed: ComputedReleaseRows, number: int = 1, at: datetime = T0
) -> PublishedTermineRelease:
    return computed_to_published(
        computed, label=f"2026-12-26.{number}", released_at=at, release_id=number
    )


# -- Files of a retracted source ------------------------------------------------------------


@pytest.mark.parametrize("with_state", [False, True])
def test_retracted_files_go_even_when_a_publish_run_was_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_state: bool
) -> None:
    """Release 2 retracts the source and is never published; release 3 must still clean up."""
    events = [_event(1, PUB, "club", T0)]
    dates = {1: [_date(1, 1, date(2027, 4, 1))]}
    first = _compute(tmp_path, events=events, dates=dates)
    empty = _compute(tmp_path, events=events, dates=dates, released=())

    releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]] = [
        (1, "2026-12-26.1", T0, ARS, first)
    ]
    monkeypatch.setattr(cli.config, "database_url", lambda: "postgresql://fake/test")
    monkeypatch.setattr(cli.db, "psycopg_url", lambda url: url)
    monkeypatch.setattr(cli.psycopg, "connect", lambda _url: _FakePublishedConnection(releases))
    webroot = tmp_path / "webroot"
    webroot.mkdir()
    args = ["publish", "--out", str(webroot)]
    if with_state:
        args += ["--state", str(tmp_path / "state.json")]

    assert cli.main([*args, "--as-of", T0.isoformat()]) == 0
    retracted = webroot / f"termin/{PUB}.ics"
    assert retracted.is_file()

    releases.append((2, "2026-12-26.2", T0 + timedelta(hours=1), ARS, empty))
    releases.append((3, "2026-12-26.3", T0 + timedelta(hours=2), ARS, empty))
    assert cli.main([*args, "--as-of", (T0 + timedelta(hours=2)).isoformat()]) == 0
    assert not retracted.exists()


class _RecordingUploader(LocalFolderUploader):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.read_paths: list[str] = []

    def read(self, rel_path: str) -> bytes | None:
        self.read_paths.append(rel_path)
        return super().read(rel_path)


def test_state_file_bounds_what_is_asked_of_the_target(tmp_path: Path) -> None:
    """With a state file, a path that went two runs ago is not asked for again."""
    events = [_event(1, PUB, "club", T0)]
    dates = {1: [_date(1, 1, date(2027, 4, 1))]}
    first = _compute(tmp_path, events=events, dates=dates)
    empty = _compute(tmp_path, events=events, dates=dates, released=())
    releases: list[tuple[int, str, datetime, str, ComputedReleaseRows]] = []
    uploader = _RecordingUploader(tmp_path / "webroot")
    for number, computed in enumerate((first, empty, empty), start=1):
        at = T0 + timedelta(hours=number)
        releases.append((number, f"2026-12-26.{number}", at, ARS, computed))
        uploader.read_paths.clear()
        publish_release(
            _FakePublishedConnection(releases),  # type: ignore[arg-type]
            uploader,
            ars=ARS,
            dtstamp=at,
            as_of=at,
            state_path=tmp_path / "state.json",
        )
    assert f"termin/{PUB}.ics" not in uploader.read_paths


def test_interrupted_upload_leaves_every_written_path_in_the_state(tmp_path: Path) -> None:
    """A path written before the connection broke is still known as ours in the next run."""

    class _BreaksOnSecondFile(LocalFolderUploader):
        written = 0

        def put_atomic(self, rel_path: str, data: bytes) -> None:
            if self.written == 1:
                raise ConnectionError(rel_path)
            super().put_atomic(rel_path, data)
            self.written += 1

    state = tmp_path / "state.json"
    root = tmp_path / "webroot"
    with pytest.raises(ConnectionError):
        sync_published_files(
            {"abo/a.xml": b"a", "abo/b.xml": b"b"}, _BreaksOnSecondFile(root), state_path=state
        )
    assert (root / "abo/a.xml").is_file()
    assert "abo/a.xml" in load_upload_state(state)

    report = sync_published_files({"abo/b.xml": b"b"}, LocalFolderUploader(root), state_path=state)
    assert report.deleted == ("abo/a.xml",)
    assert load_upload_state(state) == {"abo/b.xml"}


def test_interrupted_write_leaves_the_old_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader sees the old file or the new one, never half of one."""
    uploader = LocalFolderUploader(tmp_path)
    uploader.put_atomic("abo/alles.xml", b"old and whole")
    real_fdopen = upload.os.fdopen

    def _breaks_half_way(fd: int, mode: str) -> Any:
        handle = real_fdopen(fd, mode)

        class _Half:
            def __enter__(self) -> _Half:
                return self

            def __exit__(self, *_exc: object) -> None:
                handle.close()

            def write(self, data: bytes) -> None:
                handle.write(data[: len(data) // 2])
                handle.flush()
                raise OSError("disk full")

        return _Half()

    monkeypatch.setattr(upload.os, "fdopen", _breaks_half_way)
    with pytest.raises(OSError, match="disk full"):
        uploader.put_atomic("abo/alles.xml", b"new and longer than before")
    assert (tmp_path / "abo/alles.xml").read_bytes() == b"old and whole"
    assert [p.name for p in (tmp_path / "abo").iterdir()] == ["alles.xml"]


# -- What is new, and when it was last modified ----------------------------------------------


def test_rss_lists_a_first_published_date_that_changed_long_ago(tmp_path: Path) -> None:
    old = T0 - timedelta(days=55)
    computed = _compute(
        tmp_path,
        events=[_event(1, PUB, "club", old)],
        dates={1: [_date(1, 1, date(2027, 3, 10), changed_at=old)]},
    )
    files = build_published_files(_published(computed), dtstamp=T0, as_of=T0).files
    assert len(ET.fromstring(files["abo/vereine.xml"]).findall("./channel/item")) == 1


def test_last_modified_never_goes_back_through_join_and_undo(tmp_path: Path) -> None:
    """Published, joined, undone: each entry of the same UID is newer than the one before."""
    old = T0 - timedelta(days=50)
    day = date(2027, 2, 7)
    dates = {1: [_date(1, 1, day)], 2: [_date(2, 2, day, changed_at=old)]}
    leader = _event(1, PUB, "club", old)
    alone = _event(2, PUB_2, "tourism", old, category="veranstaltungen")
    joined = _event(2, PUB_2, "tourism", old, category="veranstaltungen", joined_into=1)
    ref = {PUB: (JoinedEventRef(2, PUB_2, "tourism", "https://tourism.neubach.example/2"),)}
    history: list[PublishedTermineRelease] = []
    seen: list[tuple[int, datetime]] = []
    for number, (follower, refs) in enumerate(((alone, {}), (joined, ref), (alone, {})), start=1):
        at = T0 + timedelta(hours=number)
        computed = _compute(
            tmp_path,
            events=[leader, follower],
            dates=dates,
            as_of=at,
            released=("club", "tourism"),
            joined=refs,
            history=history,
        )
        release = _published(computed, number, at)
        history.append(release)
        rows = [d for d in release.dates if d.event_public_id == str(PUB_2)]
        tombs = [t for t in release.tombstones if t.event_public_id == str(PUB_2)]
        entry = (rows or tombs)[0]
        seen.append((entry.sequence, entry.updated_at))
    assert seen == sorted(seen)
    assert len({sequence for sequence, _at in seen}) == 3
    assert len({at for _sequence, at in seen}) == 3


# -- One UID per date --------------------------------------------------------------------------


def test_every_date_of_a_series_has_its_own_uid_and_no_recurrence_id(tmp_path: Path) -> None:
    """Several programs drop a RECURRENCE-ID without a master, or show its first date only."""
    moved = datetime(2027, 4, 8, 20, 30, tzinfo=BERLIN)
    dates = {
        1: [
            _date(1, 1, date(2027, 4, 1)),
            _date(2, 1, date(2027, 4, 8), starts_at=moved, changed_at=T0),
        ]
    }
    computed = _compute(tmp_path, events=[_event(1, PUB, "club", T0)], dates=dates)
    raw = build_published_files(_published(computed), dtstamp=T0, as_of=T0).files["abo/vereine.ics"]
    assert b"RECURRENCE-ID" not in raw
    assert sorted(e.uid for e in parse_with_icalendar(raw)) == [
        f"{PUB}-20270401T190000@{DOMAIN}",
        f"{PUB}-20270408T190000@{DOMAIN}",
    ]


# -- Fractions of a second, contract check, counts ----------------------------------------------


def test_a_fraction_of_a_second_does_not_stop_the_run(tmp_path: Path) -> None:
    start = datetime(2027, 4, 1, 19, 0, 0, 250_000, tzinfo=BERLIN)
    computed = _compute(
        tmp_path,
        events=[_event(1, PUB, "club", T0)],
        dates={1: [_date(1, 1, date(2027, 4, 1), starts_at=start)]},
    )
    files = build_published_files(_published(computed), dtstamp=T0, as_of=T0).files
    assert b"DTSTART;TZID=Europe/Berlin:20270401T190000\r\n" in files["abo/vereine.ics"]


def test_an_answer_outside_the_contract_uploads_nothing(tmp_path: Path) -> None:
    computed = _compute(
        tmp_path,
        events=[_event(1, PUB, "club", T0)],
        dates={1: [_date(1, 1, date(2027, 4, 1))]},
    )
    good = _published(computed)
    bad = replace(good, dates=tuple(replace(d, status="postponed") for d in good.dates))
    webroot = tmp_path / "webroot"
    with pytest.raises(ContractValidationError, match=r"dates\.json"):
        publish_release(bad, LocalFolderUploader(webroot), dtstamp=T0, as_of=T0)
    assert not list(webroot.rglob("*.*"))


def test_cancelled_and_withdrawn_dates_are_not_counted_as_ahead(tmp_path: Path) -> None:
    dates = {
        1: [
            _date(1, 1, date(2027, 4, 1)),
            _date(2, 1, date(2027, 4, 8), status="withdrawn"),
            _date(3, 1, date(2027, 4, 15), status="cancelled"),
        ]
    }
    computed = _compute(tmp_path, events=[_event(1, PUB, "club", T0)], dates=dates)
    files = build_published_files(_published(computed), dtstamp=T0, as_of=T0).files
    feeds = json.loads(files["api/v1/feeds.json"])["feeds"]
    assert {f["slug"]: f["ahead"] for f in feeds}["vereine"] == 1
    sources = json.loads(files["api/v1/sources.json"])["sources"]
    assert [s["ahead"] for s in sources] == [1]
