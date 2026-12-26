"""A reading loaded twice changes nothing, whatever a series went through before."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from termine.load import load_reading

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 25, 8, 0, tzinfo=UTC)


def _filler(h: Any) -> list[Any]:
    """Other dates of the source, so that the guard over missing dates never holds a reading."""
    return [
        h.make_record(f"f{i}", f"Termin {i}", h.berlin_dt(2027, 6, 1 + i, 10)) for i in range(20)
    ]


@dataclass
class _Series:
    """A weekly series as a club's calendar app exports it, edited step by step."""

    start: date = date(2027, 1, 7)
    hour: int = 18
    count: int = 8
    excluded: set[int] = field(default_factory=set)
    moved: dict[int, tuple[int, int]] = field(default_factory=dict)

    def records(self, h: Any) -> list[Any]:
        def at(week: int, days: int = 0, hour: int | None = None) -> Any:
            day = self.start + timedelta(days=7 * week + days)
            return h.berlin_dt(day.year, day.month, day.day, self.hour if hour is None else hour)

        records = [
            h.make_record(
                "club-weekly",
                "Vereinsabend",
                at(0),
                rule=f"FREQ=WEEKLY;COUNT={self.count}",
                exdates=tuple(at(week) for week in sorted(self.excluded)),
            )
        ]
        for week, (days, hour) in sorted(self.moved.items()):
            slot = at(week)
            records.append(
                h.make_record(
                    f"club-weekly#{slot.at.isoformat()}",
                    "Vereinsabend",
                    at(week, days, hour),
                    event_key="club-weekly",
                    recurrence_id=slot,
                )
            )
        return records

    def edit(self, rng: random.Random) -> None:
        kind = rng.choice(["day", "hour", "exclude", "include", "move", "unmove", "length"])
        week = rng.randrange(self.count)
        if kind == "day":
            self.start += timedelta(days=rng.choice([-1, 1]))
            self.moved.clear()
        elif kind == "hour":
            self.hour = rng.choice([17, 18, 19])
            self.moved.clear()
        elif kind == "exclude":
            self.excluded.add(week)
            self.moved.pop(week, None)
        elif kind == "include":
            self.excluded.discard(week)
        elif kind == "move" and week not in self.excluded:
            self.moved[week] = (rng.choice([0, 1, 7, -7]), rng.choice([self.hour, 20]))
        elif kind == "unmove":
            self.moved.pop(week, None)
        elif kind == "length":
            self.count = rng.choice([6, 8, 10])
            self.excluded = {w for w in self.excluded if w < self.count}
            self.moved = {w: m for w, m in self.moved.items() if w < self.count}


def _statuses(db: Any, h: Any, day: int, hour: int) -> list[str]:
    rows = db.execute(
        """
        SELECT o.status FROM termine.occurrence o JOIN termine.event e ON e.id = o.event_id
        WHERE e.title = 'Vereinsabend' AND o.starts_at = %s ORDER BY o.id
        """,
        (h.berlin_dt(2027, 1, day, hour).at,),
    ).fetchall()
    return [row[0] for row in rows]


@pytest.mark.parametrize(
    ("shifted_start", "hour", "target_day"),
    [(date(2027, 1, 8), 18, 22), (date(2027, 1, 7), 19, 21)],
    ids=["other weekday", "other hour"],
)
def test_date_moved_onto_an_excluded_one_after_a_shift_stays_confirmed(
    make_termine_db: Any, termine_helpers: Any, shifted_start: date, hour: int, target_day: int
) -> None:
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("club")

    def load(series: _Series, at: datetime) -> Any:
        report = load_reading(
            db, h.make_reading(series.records(h) + _filler(h), fetched_at=at), source=src
        )
        assert report.held is False
        return report

    load(_Series(count=5), T0)
    load(_Series(start=shifted_start, hour=hour, count=5, excluded={2}), T0 + timedelta(hours=7))
    final = _Series(start=shifted_start, hour=hour, count=5, excluded={2}, moved={1: (7, hour)})
    t3 = T0 + timedelta(hours=14)
    load(final, t3)
    assert _statuses(db, h, target_day, hour).count("confirmed") == 1
    before = db.snapshot_tables()

    again = load(final, t3)
    assert (again.occurrences_created, again.occurrences_updated) == (0, 0)
    assert db.snapshot_tables() == before
    for n in range(1, 5):
        load(final, t3 + timedelta(hours=7 * n))
        assert _statuses(db, h, target_day, hour).count("confirmed") == 1


@pytest.mark.parametrize("block", range(4))
def test_any_reading_loaded_twice_changes_nothing(
    make_termine_db: Any, termine_helpers: Any, block: int
) -> None:
    """Two edits at a time, five readings in a row, each loaded a second time."""
    h, src = termine_helpers, termine_helpers.make_source("club")
    for seed in range(block * 25, block * 25 + 25):
        rng = random.Random(seed)
        db, series, at = make_termine_db(), _Series(), T0
        for step in range(5):
            if step:
                series.edit(rng)
                series.edit(rng)
            at += timedelta(hours=rng.choice([3, 7]))
            reading = h.make_reading(series.records(h) + _filler(h), fetched_at=at)
            load_reading(db, reading, source=src)
            before = db.snapshot_tables()
            load_reading(db, reading, source=src)
            assert db.snapshot_tables() == before, f"seed {seed}, reading {step}"


def test_what_the_source_lists_is_what_is_confirmed(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    """After any edits, the coming confirmed dates hold every date the last reading lists."""
    h, src = termine_helpers, termine_helpers.make_source("club")
    from termine.unfold import unfold_event_group

    for seed in range(60):
        rng = random.Random(1000 + seed)
        db, series, at = make_termine_db(), _Series(), T0
        for step in range(5):
            if step:
                series.edit(rng)
                series.edit(rng)
            at += timedelta(hours=7)
            load_reading(
                db, h.make_reading(series.records(h) + _filler(h), fetched_at=at), source=src
            )
        listed, _findings, _excluded = unfold_event_group(
            series.records(h), source_id="club", as_of=at
        )
        for occ in listed:
            assert occ.starts_at is not None
            count = db.execute(
                """
                SELECT count(*) FROM termine.occurrence o JOIN termine.event e ON e.id = o.event_id
                WHERE e.title = 'Vereinsabend' AND o.starts_at = %s AND o.status = 'confirmed'
                """,
                (occ.starts_at,),
            ).fetchone()[0]
            wanted = sum(1 for other in listed if other.starts_at == occ.starts_at)
            assert count >= wanted, f"seed {seed}: {occ.starts_at} is listed, not confirmed"


def test_date_that_fails_a_check_later_is_not_called_withdrawn(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    """`withdrawn` says that the source no longer lists a date; here it does."""
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("rat")
    good = h.make_record("a", "Ausschuss", h.berlin_dt(2027, 2, 10, 18))
    blank = h.make_record("a", "  ", h.berlin_dt(2027, 2, 10, 18))
    load_reading(db, h.make_reading([good, *_filler(h)], fetched_at=T0), source=src)
    for hours in (1, 8, 16):
        report = load_reading(
            db,
            h.make_reading([blank, *_filler(h)], fetched_at=T0 + timedelta(hours=hours)),
            source=src,
        )
        assert any(f.code == "missing_title" for f in report.findings)
    row = db.execute(
        """
        SELECT o.status, o.missing_since FROM termine.occurrence o
        JOIN termine.event e ON e.id = o.event_id WHERE e.title = 'Ausschuss'
        """
    ).fetchone()
    assert row == ("confirmed", None)


def test_last_coming_date_of_a_small_source_can_be_withdrawn(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("club")
    past = h.make_record("p", "Sommerfest", h.berlin_dt(2026, 11, 7, 18))
    coming = h.make_record("c", "Kohlessen", h.berlin_dt(2027, 3, 7, 18))
    load_reading(db, h.make_reading([past, coming], fetched_at=T0), source=src)
    reports = [
        load_reading(db, h.make_reading([past], fetched_at=T0 + timedelta(hours=n)), source=src)
        for n in (3, 12)
    ]
    assert [(r.held, r.occurrences_withdrawn) for r in reports] == [(False, 0), (False, 1)]


def test_dates_the_source_excludes_by_name_are_not_missing(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("club")
    load_reading(db, h.make_reading(_Series(count=5).records(h), fetched_at=T0), source=src)
    report = load_reading(
        db,
        h.make_reading(
            _Series(count=5, excluded={0, 1, 2, 3}).records(h), fetched_at=T0 + timedelta(hours=3)
        ),
        source=src,
    )
    assert report.held is False
    rows = db.execute("SELECT status FROM termine.occurrence ORDER BY starts_on").fetchall()
    assert [r[0] for r in rows] == ["cancelled"] * 4 + ["confirmed"]


def test_a_person_can_accept_that_most_dates_are_gone(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("club")
    recs = [h.make_record(f"m{i}", f"Abend {i}", h.berlin_dt(2027, 2, i, 18)) for i in range(1, 7)]
    load_reading(db, h.make_reading(recs, fetched_at=T0), source=src)
    withdrawn = []
    for hours in (3, 12):
        reading = h.make_reading(recs[:1], fetched_at=T0 + timedelta(hours=hours))
        assert load_reading(db, reading, source=src).held is True
        accepted = load_reading(db, reading, source=src, accept_missing=True)
        assert accepted.held is False
        withdrawn.append(accepted.occurrences_withdrawn)
    assert withdrawn == [0, 5]


def test_an_identity_used_again_next_year_leaves_the_past_date_alone(
    make_termine_db: Any, termine_helpers: Any
) -> None:
    """A past date is history; the same identity on a coming day is a new date of the event."""
    h, db, src = termine_helpers, make_termine_db(), termine_helpers.make_source("club")
    first = h.make_record("fest", "Sommerfest", h.berlin_dt(2027, 1, 9, 15))
    again = h.make_record("fest", "Sommerfest", h.berlin_dt(2028, 1, 8, 15))
    load_reading(db, h.make_reading([first], fetched_at=T0), source=src)
    later = T0 + timedelta(days=60)
    load_reading(db, h.make_reading([again], fetched_at=later), source=src)
    rows = db.execute(
        "SELECT starts_on, status, changed_from FROM termine.occurrence ORDER BY starts_on"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        (date(2027, 1, 9), "confirmed", None),
        (date(2028, 1, 8), "confirmed", None),
    ]


def test_rule_with_millions_of_dates_is_cut_without_building_them(termine_helpers: Any) -> None:
    from termine.checks import MAX_SERIES_OCCURRENCES
    from termine.unfold import unfold_event_group

    values = ",".join(str(n) for n in range(60))
    hours = ",".join(str(n) for n in range(24))
    rec = termine_helpers.make_record(
        "flood",
        "Flut",
        termine_helpers.berlin_dt(2027, 1, 1, 0),
        rule=f"FREQ=DAILY;BYHOUR={hours};BYMINUTE={values};BYSECOND={values}",
    )
    began = datetime.now(UTC)
    occs, findings, _excluded = unfold_event_group([rec], source_id="club", as_of=T0)
    assert len(occs) <= MAX_SERIES_OCCURRENCES
    assert any(f.code == "unsupported_rule" for f in findings)
    assert datetime.now(UTC) - began < timedelta(seconds=20)
