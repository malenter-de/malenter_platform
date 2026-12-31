"""Mutation-guard tests for review-2 finding L3 and L1/M2 boundary checks."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from election_files import (
    Contest,
    DocumentMeta,
    ElectionMeta,
    Option,
    OptionVote,
    Reading,
    ReadingNote,
    Turnout,
    Unit,
    UnitContestResult,
)
from malenter.instance import InstanceConfigError
from wahlen.answers import get_election, prepare_wahlen_data
from wahlen.checks import (
    AcceptedCheck,
    AcceptedDifference,
    CheckFailureError,
    run_election_checks,
)
from wahlen.instance import _parse_checks_toml
from wahlen.math_rules import READER_NOTE_COLLECTS_OTHER_POSTAL
from wahlen.model import BilingualText, ContestRow, NoteRow, UnitRow, reading_to_election_input
from wahlen.parties import PartyMappingError, load_party_registry
from wahlen.places import parse_places_config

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


def _prep(h: Any, elections: tuple[Any, ...], pl: Any, **kwargs: Any) -> Any:
    return prepare_wahlen_data(
        release=h.test_release,
        area=h.invented_area,
        elections=elections,
        places_config=pl,
        party_registry=REG,
        **kwargs,
    )


# --- L3: Five mutation-guard tests (one per row of review-2 table) ---


def test_l3_row1_accepted_difference_checks_second_figure(helpers: Any) -> None:
    """Row 1: accepting 60 vs 65 must NOT cover 60 vs 600."""
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=1000,
        voters=640,
        invalid=0,
        valid=640,
        votes=((1, 60), (2, 580)),
    )
    s_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=1000,
        voters=640,
        invalid=0,
        valid=640,
        votes=((1, 600), (2, 40)),
    )
    second = h.make_election("w1", units=(s_u1,))
    primary = h.make_election("w1", units=(p_u1,), second_sources=(second,))
    acc = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("Wrong second value accepted", "Wrong second value accepted"),
            differences=(
                AcceptedDifference("unit 1", "second_vote", "cdu", 60, 65),
                AcceptedDifference("unit 1", "second_vote", "spd", 580, 40),
            ),
        ),
    )
    with pytest.raises(CheckFailureError) as exc_info:
        run_election_checks(primary, places_config=pl, party_registry=REG, accepted_checks=acc)
    assert "primary 60 != second 600" in str(exc_info.value)


def test_l3_row2_accepted_difference_checks_source_id(helpers: Any) -> None:
    """Row 2: an acceptance scoped to source='s1' must NOT cover a diff in 's2'."""
    h = helpers
    pl = _places(("a", ["1"]))
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s1_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 60), (2, 40)),
    )
    s2_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=100,
        invalid=0,
        valid=100,
        votes=((1, 65), (2, 35)),
    )
    s1 = h.make_election("w1", units=(s1_u1,))
    s1 = s1.__class__(**{**s1.__dict__, "sources": (h.make_source("s1", role="second_source"),)})
    s2 = h.make_election("w1", units=(s2_u1,))
    s2 = s2.__class__(**{**s2.__dict__, "sources": (h.make_source("s2", role="second_source"),)})
    primary = h.make_election("w1", units=(p_u1,), second_sources=(s1, s2))

    acc_wrong_src = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("Only s1 accepted", "Only s1 accepted"),
            differences=(
                AcceptedDifference("unit 1", "second_vote", "cdu", 60, 65, source="s1"),
                AcceptedDifference("unit 1", "second_vote", "spd", 40, 35, source="s1"),
            ),
        ),
    )
    with pytest.raises(CheckFailureError):
        run_election_checks(
            primary, places_config=pl, party_registry=REG, accepted_checks=acc_wrong_src
        )

    acc_right_src = (
        AcceptedCheck(
            election="w1",
            check="second_source",
            reason=BilingualText("s2 accepted", "s2 accepted"),
            differences=(
                AcceptedDifference("unit 1", "second_vote", "cdu", 60, 65, source="s2"),
                AcceptedDifference("unit 1", "second_vote", "spd", 40, 35, source="s2"),
            ),
        ),
    )
    checks = run_election_checks(
        primary, places_config=pl, party_registry=REG, accepted_checks=acc_right_src
    )
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is False
    assert sec.note is not None and "s2 accepted" in sec.note


@pytest.mark.parametrize(
    "note_message",
    [
        "Ballot box 001 (code 01) was counted in 002 (031590099099)",
        "Polling district 001 (031590016016) was counted in 002 / 031590099099",
    ],
)
def test_l3_row3_merged_ballot_box_cross_municipality_partner_refuses_all_places(
    note_message: str,
    helpers: Any,
) -> None:
    """Row 3: a merged partner in another municipality must refuse all ballot boxes."""
    h = helpers
    pl = _places(("a", ["1"]), ("b", ["2"]), ("c", ["3"]))

    def _u(num: str, voters: int, ref: str) -> UnitRow:
        return h.make_unit(
            num,
            postal_mode="included",
            entitled=200,
            voters=voters,
            invalid=0,
            valid=voters,
            votes=((1, voters // 2), (2, voters - voters // 2)),
            source_ref=ref,
        )

    e1 = h.make_election(
        "w1",
        election_date=date(2017, 9, 24),
        units=(_u("1", 100, "e1:1"), _u("2", 100, "e1:2"), _u("3", 100, "e1:3")),
    )
    e2 = h.make_election(
        "w2",
        election_date=date(2021, 9, 26),
        units=(_u("1", 0, "e2:1"), _u("2", 100, "e2:2"), _u("3", 110, "e2:3")),
        notes=(
            NoteRow(
                "merged_ballot_box",
                note_message,
                "e2:1",
                partner_area="031590099099",
                partner_number="002",
            ),
        ),
    )
    det = get_election(_prep(h, (e1, e2), pl), h.invented_ars, "w2")
    for place_res in det["places"]:
        assert place_res["contests"][0]["options"][0]["comparison"]["with"] is None, (
            f"Place {place_res['slug']} must not be compared when partner is in another municipality"
        )


def test_l3_row4_unmapped_other_municipality_local_group_with_zero_votes_passes(
    helpers: Any,
) -> None:
    """Row 4: unmapped local group with 0 votes in this municipality must not stop the run."""
    h = helpers
    pl = _places(("a", ["1"]))
    contest = ContestRow(
        kind="single",
        position=1,
        options=(
            h.make_option(1, "CDU"),
            h.make_option(2, "SPD"),
            h.make_option(3, "Wählergemeinschaft Nachbardorf"),
        ),
    )
    el_zero = h.make_election(
        "gw-2023",
        kind="municipal_council",
        contests=(contest,),
        units=(
            h.make_unit(
                "1",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=100,
                invalid=0,
                valid=100,
                votes=((1, 60), (2, 40), (3, 0)),
            ),
        ),
    )
    det = get_election(_prep(h, (el_zero,), pl), h.invented_ars, "gw-2023")
    opt_names = [o["printed_name"] for o in det["result"][0]["options"]]
    assert opt_names == ["CDU", "SPD"]

    el_nonzero = h.make_election(
        "gw-2023",
        kind="municipal_council",
        contests=(contest,),
        units=(
            h.make_unit(
                "1",
                contest_kind="single",
                postal_mode="included",
                entitled=200,
                voters=101,
                invalid=0,
                valid=101,
                votes=((1, 60), (2, 40), (3, 1)),
            ),
        ),
    )
    with pytest.raises(PartyMappingError):
        _prep(h, (el_nonzero,), pl)


def test_l3_row5_mixed_election_kinds_drops_notes_of_dropped_units(helpers: Any) -> None:
    """Row 5: notes attached to dropped units in a mixed file must not reach the reader."""
    h = helpers
    pl = _places(("a", ["1"]))
    reading = Reading(
        document=DocumentMeta(sha256="a" * 64, filename="mixed.xlsx"),
        election=ElectionMeta(kind=None, election_date=date(2018, 5, 6)),
        result_status="final",
        contests=(
            Contest(
                kind="single",
                position=1,
                options=(
                    Option(
                        position=1,
                        kind="list",
                        printed_name="CDU",
                        printed_short="CDU",
                        source_column="CDU",
                    ),
                    Option(
                        position=2,
                        kind="list",
                        printed_name="SPD",
                        printed_short="SPD",
                        source_column="SPD",
                    ),
                ),
            ),
        ),
        units=(
            Unit(
                area_key=h.invented_ars,
                number="1",
                printed_name="Dorf 1",
                kind="ballot_box",
                postal_mode="included",
                source_ref="mixed.xlsx:row2",
                areas=(),
                election_kind="district_council",
                contests=(
                    UnitContestResult(
                        contest_kind="single",
                        contest_position=1,
                        turnout=Turnout(
                            entitled=200,
                            entitled_with_card=40,
                            voters=120,
                            invalid=0,
                            valid=120,
                        ),
                        votes=(OptionVote(1, 72), OptionVote(2, 48)),
                    ),
                ),
            ),
            Unit(
                area_key=h.invented_ars,
                number="2",
                printed_name="Stadtbezirk",
                kind="ballot_box",
                postal_mode="included",
                source_ref="mixed.xlsx:row3",
                areas=(),
                election_kind="municipal_council",
                contests=(
                    UnitContestResult(
                        contest_kind="single",
                        contest_position=1,
                        turnout=Turnout(
                            entitled=200,
                            entitled_with_card=40,
                            voters=260,
                            invalid=0,
                            valid=260,
                        ),
                        votes=(OptionVote(1, 140), OptionVote(2, 120)),
                    ),
                ),
            ),
        ),
        notes=(
            ReadingNote(
                code="mixed_election_kinds",
                message="File mixes county and independent-city municipal elections.",
                source_ref=None,
            ),
            ReadingNote(
                code="collects_other_postal_votes",
                message="Dropped city unit collected outside postal votes.",
                source_ref="mixed.xlsx:row3",
            ),
        ),
    )
    el = reading_to_election_input(
        reading,
        slug="kreiswahl-2018",
        kind="district_council",
        election_date=date(2018, 5, 6),
        round_no=1,
        title=BilingualText(de="Kreistagswahl 2018", en="County council election 2018"),
        sources=(h.make_source("kw-2018"),),
    )
    assert all(n.source_ref != "mixed.xlsx:row3" for n in el.notes)
    det = get_election(_prep(h, (el,), pl), h.invented_ars, "kreiswahl-2018")
    assert READER_NOTE_COLLECTS_OTHER_POSTAL.to_dict() not in det.get("notes", [])
    assert det["result"][0]["turnout"]["turnout_percent"] == 60.0
    assert det["result"][0]["options"][0]["share_percent"] == 60.0


# --- L1/M2 extra boundary guards ---


def test_l1_checks_toml_rejects_bool_and_blank_string_diff_values(tmp_path: Path) -> None:
    bad_bool = tmp_path / "bool.toml"
    bad_bool.write_text(
        '[[accepted]]\nelection = "w1"\ncheck = "second_source"\nreason = {de = "r", en = "r"}\n'
        '[[accepted.difference]]\nunit = "units"\ncontest = "second_vote"\n'
        'field = "unit_set"\nprimary = true\nsecond = "none"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError):
        _parse_checks_toml(bad_bool)

    bad_blank = tmp_path / "blank.toml"
    bad_blank.write_text(
        '[[accepted]]\nelection = "w1"\ncheck = "second_source"\nreason = {de = "r", en = "r"}\n'
        '[[accepted.difference]]\nunit = "units"\ncontest = "second_vote"\n'
        'field = "unit_set"\nprimary = "   "\nsecond = "none"\n',
        encoding="utf-8",
    )
    with pytest.raises(InstanceConfigError):
        _parse_checks_toml(bad_blank)


def test_m2_complete_second_source_with_extra_zero_column_has_no_note(helpers: Any) -> None:
    """Zero-vote nationwide columns on a complete primary must not trigger a partial note."""
    h = helpers
    pl = _places(("a", ["1"]))
    p_contest = ContestRow(
        kind="second_vote",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD"), h.make_option(3, "CSU")),
    )
    s_contest = ContestRow(
        kind="second_vote",
        position=1,
        options=(h.make_option(1, "CDU"), h.make_option(2, "SPD")),
    )
    p_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58), (3, 0)),
    )
    s_u1 = h.make_unit(
        "1",
        postal_mode="included",
        entitled=200,
        voters=120,
        invalid=2,
        valid=118,
        votes=((1, 60), (2, 58)),
    )
    second = h.make_election("w1", contests=(s_contest,), units=(s_u1,))
    primary = h.make_election("w1", contests=(p_contest,), units=(p_u1,), second_sources=(second,))
    checks = run_election_checks(primary, places_config=pl, party_registry=REG)
    sec = next(c for c in checks if c.name == "second_source")
    assert sec.passed is True
    assert sec.note is None
