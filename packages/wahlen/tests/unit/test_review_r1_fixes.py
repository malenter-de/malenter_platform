"""Failing reproduction tests for ``review_1.md`` code findings (M1, M2, L1, L4, L8, L9)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import AcceptedCheck, CheckFailureError, run_election_checks
from wahlen.freeze import load_election_inputs_from_archive
from wahlen.instance import load_elections_instance
from wahlen.model import (
    BilingualText,
    ContestRow,
    NoteRow,
    OptionSeatRow,
    ReadingContradictionError,
    SeatAllocationRow,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
    reading_to_election_input,
)
from wahlen.parties import load_party_registry
from wahlen.places import parse_places_config
from wahlen.seats import extract_election_seats

pytestmark = pytest.mark.unit

REG = load_party_registry()


def _places(*groups: tuple[str, list[str]]) -> Any:
    return parse_places_config(
        {
            "place": [
                {
                    "slug": slug,
                    "name": slug.title(),
                    "units": [
                        {
                            "elections": {"from": date(1990, 1, 1)},
                            "numbers": nums,
                            "evidence": {"de": f"Beleg für {slug}", "en": f"Evidence for {slug}"},
                        }
                    ],
                }
                for slug, nums in groups
            ]
        },
        Path("places.toml"),
    )


# --- M1: Partial second-source comparison must never publish passed: true silently ---


def test_m1_contest_missing_from_second_source_is_said(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    opts = (h.make_option(1, "CDU"), h.make_option(2, "SPD"))
    c1 = ContestRow(kind="first_vote", position=1, options=opts)
    c2 = ContestRow(kind="second_vote", position=2, options=opts)
    u_both = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="p:r2",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 55), VoteRow(2, 45)),
            ),
        ),
    )
    u_second_only = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="s:r2",
        contests=(u_both.contests[1],),
    )
    second = h.make_election("btw-2021", contests=(c2,), units=(u_second_only,))
    primary = h.make_election(
        "btw-2021", contests=(c1, c2), units=(u_both,), second_sources=(second,)
    )
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is None
    assert sec.status == "not_compared"
    assert sec.note is not None and "first_vote" in sec.note


def test_m1_two_seconds_one_red_accepted_one_uncompared_is_said(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s1_u = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 61), (2, 39)),
    )
    s2_u = h.make_unit(
        "1",
        postal_mode="separate",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s1 = h.make_election("w1", units=(s1_u,))
    s2 = h.make_election("w2", units=(s2_u,))
    primary = h.make_election("w1", units=(p_u,), second_sources=(s1, s2))
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG)
    # Even when s1 fails, s2 being uncompared must be named in the check note
    sec_fail = next(f for f in exc_info.value.failures if f.name == "second_source")
    assert sec_fail.note is not None
    assert "src-w2" in sec_fail.note
    assert "not compared" in sec_fail.note


def test_m1_second_source_duplicate_district_not_swallowed(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    # First row has CDU=1 (wrong!), second row has CDU=60 with same canonical district number "1"
    s_bad = h.make_unit(
        "001",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 1), (2, 99)),
        source_ref="s:row 2",
    )
    s_good = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
        source_ref="s:row 3",
    )
    second = h.make_election("w1", units=(s_bad, s_good))
    primary = h.make_election("w1", units=(p_u,), second_sources=(second,))
    with pytest.raises(CheckFailureError, match="duplicate"):
        run_election_checks(primary, places_config=pl, party_registry=REG)


def test_m1_one_contest_skipped_for_basis_while_other_matches_is_said(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    opts = (h.make_option(1, "CDU"), h.make_option(2, "SPD"))
    c1 = ContestRow(kind="first_vote", position=1, options=opts)
    c2 = ContestRow(kind="second_vote", position=2, options=opts)
    p_u = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="p:r2",
        contests=(
            UnitContestRow(
                contest_kind="first_vote",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
            ),
            UnitContestRow(
                contest_kind="second_vote",
                contest_position=2,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 55), VoteRow(2, 45)),
            ),
        ),
    )
    # Second source has first_vote with unknown postal_mode (total) and second_vote matching
    s_u_c1 = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode=None,
        source_ref="s:r2",
        contests=(p_u.contests[0],),
    )
    s_u_c2 = UnitRow(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="s:r3",
        contests=(p_u.contests[1],),
    )
    second = h.make_election("btw-2021", contests=(c1, c2), units=(s_u_c1, s_u_c2))
    primary = h.make_election("btw-2021", contests=(c1, c2), units=(p_u,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is None
    assert sec.status == "not_compared"
    assert sec.note is not None and "first_vote" in sec.note


# --- M2: Every difference must be named (no [:5] truncation) and acceptance needs figures ---


def test_m2_every_second_source_difference_is_named_without_truncation(helpers: Any) -> None:
    h = helpers
    pl = _places(*((f"p{i}", [str(i)]) for i in range(1, 9)))
    p_units = tuple(
        h.make_unit(
            str(i),
            postal_mode="included",
            entitled=200,
            voters=100,
            invalid=0,
            valid=100,
            votes=((1, 60), (2, 40)),
        )
        for i in range(1, 9)
    )
    s_units = tuple(
        h.make_unit(
            str(i),
            postal_mode="included",
            entitled=200,
            voters=100,
            invalid=0,
            valid=100,
            votes=((1, 61), (2, 39)),
        )
        for i in range(1, 9)
    )
    second = h.make_election("w1", units=s_units)
    primary = h.make_election("w1", units=p_units, second_sources=(second,))
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG)
    note = exc_info.value.failures[0].note or ""
    for i in range(1, 9):
        assert f"unit {i}" in note, f"unit {i} was silently truncated from note: {note}"


def test_m2_acceptance_without_structured_figures_is_refused(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    p_u = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s_u = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 61), (2, 39)),
    )
    primary = h.make_election(
        "w1", units=(p_u,), second_sources=(h.make_election("w1", units=(s_u,)),)
    )
    blanket = (
        AcceptedCheck(election="w1", check="second_source", reason=BilingualText("known", "known")),
    )
    with pytest.raises(CheckFailureError, match="second_source"):
        run_election_checks(primary, places_config=pl, party_registry=REG, accepted_checks=blanket)


# --- L1: postal_district_exceeds_cards & unlinked_postal_district basis, bb_result, note ---


def test_l1_postal_exceeds_cards_uses_without_postal_and_keeps_ballot_box_result(
    helpers: Any,
) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    el = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
                source_ref="f:r2",
            ),
            h.make_unit(
                "001",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=150,
                invalid=0,
                valid=150,
                votes=((1, 80), (2, 70)),
                source_ref="f:r3",
            ),
        ),
        notes=(
            NoteRow(
                code="postal_district_exceeds_cards", message="Exceeds cards", source_ref="f:r3"
            ),
        ),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(el,),
        places_config=pl,
        party_registry=REG,
    )
    det = get_election(data, h.invented_ars, "landtagswahl-2022")
    assert det["result"][0]["turnout"]["basis"] == "without_postal"
    assert det["result"][0]["turnout"]["turnout_percent"] is None
    assert all(o["share_percent"] is None for o in det["result"][0]["options"])
    assert len(det["ballot_box_result"]) == 1
    assert det["ballot_box_result"][0]["turnout"]["basis"] == "ballot_box"
    assert any("ohne Briefwahl" in n["de"] for n in det["notes"])
    assert any("without postal" in n["en"].lower() for n in det["notes"])


def test_l1_unlinked_postal_note_does_not_claim_other_municipalities(helpers: Any) -> None:
    h = helpers
    pl = _places(("a", ["1"]))
    el = h.make_election(
        "landtagswahl-2022",
        kind="state",
        election_date=date(2022, 5, 8),
        units=(
            h.make_unit(
                "1",
                postal_mode="separate",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40)),
                source_ref="f:r2",
            ),
            h.make_unit(
                "001",
                kind="postal",
                postal_mode=None,
                entitled=0,
                with_card=0,
                voters=30,
                invalid=0,
                valid=30,
                votes=((1, 18), (2, 12)),
                source_ref="f:r3",
            ),
        ),
        notes=(
            NoteRow(code="unlinked_postal_district", message="No linked muni", source_ref="f:r3"),
        ),
    )
    data = prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=(el,),
        places_config=pl,
        party_registry=REG,
    )
    det = get_election(data, h.invented_ars, "landtagswahl-2022")
    assert det["result"][0]["turnout"]["basis"] == "without_postal"
    assert len(det["ballot_box_result"]) == 1
    assert not any("weiterer Kommunen" in n["de"] for n in det["notes"])
    assert not any("other local authorities" in n["en"].lower() for n in det["notes"])
    assert any("nicht eindeutig" in n["de"] or "keiner Kommune" in n["de"] for n in det["notes"])


# --- L4: Declared source format must be enforced ---


def test_l4_declared_source_format_mismatch_stops_freeze(
    tmp_path: Path,
    helpers: Any,
    empty_catalogue: Path,
    sandbox_worker_without_bwrap: None,
) -> None:
    _ = sandbox_worker_without_bwrap
    h = helpers
    archive = tmp_path / "archive"
    inst = tmp_path / "muni"
    (inst / "elections").mkdir(parents=True)
    header = (
        "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wahlberechtigte ohne Sperrvermerk (A1);"
        "Wahlberechtigte mit Sperrvermerk (A2);Wahlberechtigte nach § 25 Abs. 2 BWO (A3);"
        "Wähler (B);Wähler mit Wahlschein (B1);Ungültig;Gültig;CDU;SPD"
    )
    csv_ok = f"Europawahl 2024\n{header}\n03;1;59;0016;016;001;0;200;180;20;0;100;0;0;100;60;40\n"
    sha_z = h.write_federal_zip(archive / "ew24.zip", csv_member="ew24.csv", csv_text=csv_ok)
    (inst / "instance.toml").write_text(
        f'[area]\nars = "{h.invented_ars}"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "elections" / "places.toml").write_text(
        '[[place]]\nslug = "a"\nname = "A"\n[[place.units]]\n'
        'elections = { from = 2000-01-01 }\nnumbers = ["1"]\nevidence = { de = "B", en = "E" }\n',
        encoding="utf-8",
    )
    # Wrong format declared: federal ZIP declared as state_workbook
    (inst / "elections" / "sources.toml").write_text(
        f"""
[[election]]
slug = "europawahl-2024"
kind = "european"
date = 2024-06-09
round = 1
title = {{ de = "Europawahl 2024", en = "European election 2024" }}

[[election.source]]
id = "bad-fmt"
format = "state_workbook"
file = "ew24.zip"
publisher = "Pub"
title = "EW"
official_url = "https://example.invalid/ew24.zip"
sha256 = "{sha_z}"
retrieved_on = 2026-12-25
channel = "official"
role = "primary"
""",
        encoding="utf-8",
    )
    cfg = load_elections_instance(inst, catalogue_dir=empty_catalogue)
    with pytest.raises(ValueError, match="format"):
        load_election_inputs_from_archive(cfg, archive)


# --- L8: seats.py must not publish unchecked women+men sum when awarded is None or drop partial gender ---


def test_l8_seats_refuses_unchecked_gender_sum_without_awarded_and_partial_gender(
    helpers: Any,
) -> None:
    h = helpers
    opts = (h.make_option(1, "CDU"), h.make_option(2, "SPD"))
    # Case 1: awarded is None, group 1 has women+men (no seats col), group 2 has partial women=2, men=None
    alloc_partial = SeatAllocationRow(
        regular=None,
        awarded=None,
        options=(
            OptionSeatRow(option_position=1, seats=None, women=2, men=3),
            OptionSeatRow(option_position=2, seats=None, women=2, men=None),
        ),
    )
    unit = UnitRow(
        area_key=h.invented_ars,
        number="",
        printed_name=None,
        kind="total",
        postal_mode="included",
        source_ref="m:r2",
        contests=(
            UnitContestRow(
                contest_kind="single",
                contest_position=1,
                turnout=TurnoutRow(entitled=200, voters=100, invalid=0, valid=100),
                votes=(VoteRow(1, 60), VoteRow(2, 40)),
                seats=alloc_partial,
            ),
        ),
    )
    el = h.make_election(
        "gemeindewahl-2018",
        kind="municipal_council",
        contests=(ContestRow(kind="single", position=1, options=opts),),
        printed_totals=(unit,),
    )
    pmap = {("single", 1, 1): "cdu", ("single", 1, 2): "spd"}
    with pytest.raises(ValueError, match=r"awarded|women|men|seat"):
        extract_election_seats(el, pmap)


# --- L9: Unlabelled unit in a mixed_election_kinds reading must be refused ---


def test_l9_unlabelled_unit_in_mixed_election_kinds_is_refused(helpers: Any) -> None:
    h = helpers
    u_dc = SimpleNamespace(
        area_key=h.invented_ars,
        number="1",
        printed_name="Dorf 1",
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:r2",
        election_kind="district_council",
        contests=(),
    )
    u_unlabelled = SimpleNamespace(
        area_key=h.invented_ars,
        number="2",
        printed_name="Dorf 2",
        kind="ballot_box",
        postal_mode="included",
        source_ref="f:r3",
        election_kind=None,
        contests=(),
    )
    fake_reading = SimpleNamespace(
        election=SimpleNamespace(kind=None, election_date=date(2018, 5, 6), year=2018, round=1),
        result_status="final",
        contests=(),
        units=(u_dc, u_unlabelled),
        printed_totals=(),
        notes=(NoteRow(code="mixed_election_kinds", message="Mixed file"),),
    )
    with pytest.raises(ReadingContradictionError, match=r"election_kind|unlabelled|missing"):
        reading_to_election_input(
            fake_reading,
            slug="kreiswahl-2018",
            kind="district_council",
            election_date=date(2018, 5, 6),
            round_no=1,
            title=BilingualText(de="Kreistagswahl 2018", en="County council election 2018"),
            sources=(h.make_source("sn-2018"),),
        )
