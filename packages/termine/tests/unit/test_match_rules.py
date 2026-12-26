"""Pure unit tests for cross-source matching rules (items 4, 6, 7, 8, 9, 10)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from termine.identity import compute_public_id
from termine.rules import (
    JoinInvariantError,
    MatchEvent,
    MatchOccurrence,
    decide_matches,
    validate_join_map,
)

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
AS_OF = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def _occ(
    occ_id: int,
    day: date,
    hour: int | None = 18,
    *,
    orig_day: date | None = None,
    orig_hour: int | None = None,
    status: str = "confirmed",
) -> MatchOccurrence:
    o_day = orig_day or day
    if hour is None:
        starts_at = None
        o_time = None if orig_hour is None else time(orig_hour, 0)
    else:
        starts_at = datetime(day.year, day.month, day.day, hour, 0, tzinfo=BERLIN)
        o_time = time(hour if orig_hour is None else orig_hour, 0)
    return MatchOccurrence(
        id=occ_id,
        original_starts_on=o_day,
        original_start_time=o_time,
        starts_on=day,
        starts_at=starts_at,
        status=status,
    )


def _ev(
    event_id: int,
    source_id: str,
    event_key: str,
    title: str,
    occs: tuple[MatchOccurrence, ...],
    *,
    rank: int = 2,
    place_id: int | None = 1,
    location_text: str | None = "Rathaus",
    council_meeting: str | None = None,
    joined_into: int | None = None,
) -> MatchEvent:
    return MatchEvent(
        event_id=event_id,
        public_id=compute_public_id(source_id, event_key),
        source_id=source_id,
        source_rank=rank,
        event_key=event_key,
        title=title,
        place_id=place_id,
        location_text=location_text,
        council_meeting=council_meeting,
        current_joined_into=joined_into,
        occurrences=occs,
    )


class TestJoinInvariantsAndCertainMatches:
    """Items 4, 6, 10: invariants, certain joins, original_* slots, date-only and non-joinable pairs."""

    def test_validate_join_map_rejects_self_and_chained_joins(self) -> None:
        with pytest.raises(JoinInvariantError, match="itself"):
            validate_join_map({1: 1})
        with pytest.raises(JoinInvariantError, match="itself joined"):
            validate_join_map({2: 1, 3: 2})
        validate_join_map({2: 1, 3: 1})

    def test_certain_match_by_place_id_and_by_printed_text_without_place_id(self) -> None:
        ev1 = _ev(
            1, "parish", "p1", "Sonntagsgottesdienst", (_occ(1, date(2027, 2, 7), 10),), rank=1
        )
        ev2 = _ev(
            2,
            "tourism",
            "t1",
            "sonntagsgottesdienst!",
            (_occ(2, date(2027, 2, 7), 10),),
            rank=3,
        )
        res = decide_matches([ev1, ev2], as_of=AS_OF)
        assert res.joins == {2: 1}
        assert res.likely_duplicates == ()

        # Both without place_id: equal non-empty printed texts join; empty printed texts do NOT join.
        u1 = _ev(
            10,
            "club_a",
            "a1",
            "Flohmarkt",
            (_occ(10, date(2027, 3, 1), 9),),
            rank=1,
            place_id=None,
            location_text="Festwiese \u2013 Nord!",
        )
        u2 = _ev(
            11,
            "club_b",
            "b1",
            "Flohmarkt",
            (_occ(11, date(2027, 3, 1), 9),),
            rank=3,
            place_id=None,
            location_text="festwiese - nord",
        )
        assert decide_matches([u1, u2], as_of=AS_OF).joins == {11: 10}

        e1 = _ev(
            20,
            "club_a",
            "a2",
            "Treffen",
            (_occ(20, date(2027, 3, 2), 18),),
            rank=1,
            place_id=None,
            location_text=None,
        )
        e2 = _ev(
            21,
            "club_b",
            "b2",
            "Treffen",
            (_occ(21, date(2027, 3, 2), 18),),
            rank=3,
            place_id=None,
            location_text="",
        )
        res_empty = decide_matches([e1, e2], as_of=AS_OF)
        assert res_empty.joins == {}
        assert res_empty.likely_duplicates == ()

    def test_matches_leader_original_slot_and_any_status_plus_date_only_rules(self) -> None:
        # Leader moved 10:00 -> 11:00 and cancelled; candidate still lists 10:00 -> still joins!
        leader = _ev(
            1,
            "parish",
            "p1",
            "Andacht",
            (
                _occ(
                    1,
                    date(2027, 2, 14),
                    11,
                    orig_day=date(2027, 2, 14),
                    orig_hour=10,
                    status="cancelled",
                ),
            ),
            rank=1,
        )
        cand = _ev(2, "tourism", "t1", "Andacht", (_occ(2, date(2027, 2, 14), 10),), rank=3)
        assert decide_matches([leader, cand], as_of=AS_OF).joins == {2: 1}

        # Two date-only occurrences on the same day match; timed vs date-only do NOT join (likely).
        d1 = _ev(10, "a", "k1", "Stadtfest", (_occ(10, date(2027, 5, 1), None),), rank=1)
        d2 = _ev(11, "b", "k2", "Stadtfest", (_occ(11, date(2027, 5, 1), None),), rank=3)
        assert decide_matches([d1, d2], as_of=AS_OF).joins == {11: 10}

        d3 = _ev(12, "b", "k3", "Stadtfest", (_occ(12, date(2027, 5, 1), 10),), rank=3)
        res_mixed = decide_matches([d1, d3], as_of=AS_OF)
        assert res_mixed.joins == {}
        assert len(res_mixed.likely_duplicates) == 1
        assert res_mixed.likely_duplicates[0].differs == ("start",)

    def test_no_new_join_without_coming_dates(self) -> None:
        past1 = _ev(1, "a", "k1", "Altes Fest", (_occ(1, date(2026, 11, 1), 18),), rank=1)
        past2 = _ev(2, "b", "k2", "Altes Fest", (_occ(2, date(2026, 11, 1), 18),), rank=3)
        assert decide_matches([past1, past2], as_of=AS_OF).joins == {}

    def test_council_systems_and_same_source_never_join(self) -> None:
        # Two council systems (council_meeting set OR ALLRIS-Sitzung-* keys) never join or show likely.
        c1 = _ev(
            1,
            "muni_rat",
            "ALLRIS-Sitzung-12",
            "Hauptausschuss",
            (_occ(1, date(2027, 2, 10), 18),),
            council_meeting="12",
        )
        c2 = _ev(
            2,
            "kreis_rat",
            "ALLRIS-Sitzung-12",
            "Hauptausschuss",
            (_occ(2, date(2027, 2, 10), 18),),
            council_meeting=None,
        )
        res_council = decide_matches([c1, c2], as_of=AS_OF)
        assert res_council.joins == {}
        assert res_council.likely_duplicates == ()

        # One council meeting and one non-council announcement CAN join.
        non_c = _ev(
            3, "muni_events", "evt-99", "Hauptausschuss", (_occ(3, date(2027, 2, 10), 18),), rank=3
        )
        assert decide_matches([c1, non_c], as_of=AS_OF).joins == {3: 1}

        # Two events of one source never join or show likely.
        s1 = _ev(10, "club", "k1", "Training", (_occ(10, date(2027, 2, 10), 18),), rank=1)
        s2 = _ev(11, "club", "k2", "Training", (_occ(11, date(2027, 2, 10), 18),), rank=1)
        res_same = decide_matches([s1, s2], as_of=AS_OF)
        assert res_same.joins == {}
        assert res_same.likely_duplicates == ()


class TestLeaderOrderingLikelyAndUnjoining:
    """Items 7, 8, 9: leader tie-breakers, withdrawn vs cancelled, likely branches, past joins & unjoin."""

    def test_leader_order_rank_source_id_withdrawn_vs_cancelled(self) -> None:
        # All coming dates withdrawn does not lead while another could.
        w_low = _ev(
            1,
            "a_parish",
            "k1",
            "Konzert",
            (_occ(1, date(2027, 4, 1), 19, status="withdrawn"),),
            rank=1,
        )
        active_high = _ev(2, "z_tourism", "k2", "Konzert", (_occ(2, date(2027, 4, 1), 19),), rank=3)
        assert decide_matches([w_low, active_high], as_of=AS_OF).joins == {1: 2}

        # Cancelled by source DOES still lead over higher rank.
        c_low = _ev(
            1,
            "a_parish",
            "k1",
            "Konzert",
            (_occ(1, date(2027, 4, 1), 19, status="cancelled"),),
            rank=1,
        )
        assert decide_matches([c_low, active_high], as_of=AS_OF).joins == {2: 1}

        # Same rank -> lower source_id leads.
        s_b = _ev(10, "b_src", "k1", "Lesung", (_occ(10, date(2027, 4, 2), 18),), rank=2)
        s_a = _ev(11, "a_src", "k9", "Lesung", (_occ(11, date(2027, 4, 2), 18),), rank=2)
        assert decide_matches([s_b, s_a], as_of=AS_OF).joins == {10: 11}

    def test_all_three_likely_branches_and_non_likely_separate_events(self) -> None:
        day = date(2027, 4, 10)
        # Branch 1a: same place, title differs
        a = _ev(1, "s1", "k1", "Frühlingskonzert", (_occ(1, day, 19),), rank=1, place_id=5)
        b = _ev(2, "s2", "k2", "Konzert im Frühling", (_occ(2, day, 19),), rank=2, place_id=5)
        r1 = decide_matches([a, b], as_of=AS_OF)
        assert r1.joins == {} and len(r1.likely_duplicates) == 1
        assert r1.likely_duplicates[0].differs == ("title",)
        assert r1.likely_duplicates[0].day == day

        # Branch 1b: same place, start differs
        c = _ev(3, "s2", "k3", "Frühlingskonzert", (_occ(3, day, 20),), rank=2, place_id=5)
        r2 = decide_matches([a, c], as_of=AS_OF)
        assert r2.joins == {} and len(r2.likely_duplicates) == 1
        assert r2.likely_duplicates[0].differs == ("start",)

        # Branch 2: same title and start, place missing on one side
        d = _ev(
            4,
            "s2",
            "k4",
            "Frühlingskonzert",
            (_occ(4, day, 19),),
            rank=2,
            place_id=None,
            location_text=None,
        )
        r3 = decide_matches([a, d], as_of=AS_OF)
        assert r3.joins == {} and len(r3.likely_duplicates) == 1
        assert r3.likely_duplicates[0].differs == ("place_missing",)

        # Branch 3: everything matches item 6 except candidate has an extra coming date leader lacks
        e = _ev(
            5,
            "s2",
            "k5",
            "Frühlingskonzert",
            (_occ(5, day, 19), _occ(6, date(2027, 4, 17), 19)),
            rank=2,
            place_id=5,
        )
        r4 = decide_matches([a, e], as_of=AS_OF)
        assert r4.joins == {} and len(r4.likely_duplicates) == 1
        assert r4.likely_duplicates[0].differs == ("extra_coming_date",)

        # Different known places on same day -> two events, NOT likely!
        f = _ev(6, "s2", "k6", "Frühlingskonzert", (_occ(7, day, 19),), rank=2, place_id=99)
        r5 = decide_matches([a, f], as_of=AS_OF)
        assert r5.joins == {} and r5.likely_duplicates == ()

    def test_past_join_stays_while_broken_active_join_is_undone_and_reported(self) -> None:
        # Both events have no coming dates any more -> existing join stays intact.
        past_lead = _ev(
            1, "parish", "p1", "Weihnachtsfeier", (_occ(1, date(2026, 12, 20), 17),), rank=1
        )
        past_sub = _ev(
            2,
            "tourism",
            "t1",
            "Weihnachtsfeier (alt)",
            (_occ(2, date(2026, 12, 20), 17),),
            rank=3,
            joined_into=1,
        )
        res_past = decide_matches([past_lead, past_sub], as_of=AS_OF)
        assert res_past.joins == {2: 1}
        assert res_past.unjoined == ()

        # Active join whose title diverged -> undone and reported in unjoined.
        lead = _ev(10, "parish", "p2", "Gottesdienst", (_occ(10, date(2027, 2, 1), 10),), rank=1)
        sub = _ev(
            11,
            "tourism",
            "t2",
            "Anderer Titel",
            (_occ(11, date(2027, 2, 1), 10),),
            rank=3,
            joined_into=10,
        )
        res_broken = decide_matches([lead, sub], as_of=AS_OF)
        assert res_broken.joins == {}
        assert len(res_broken.unjoined) == 1
        assert res_broken.unjoined[0].event_id == 11
        assert res_broken.unjoined[0].previous_leader_id == 10
